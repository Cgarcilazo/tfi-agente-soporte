"""LangGraph agent loop with Human-in-the-Loop before any action with side effects.

    START → intent_gate ──(fuera_de_alcance)──→ finalize
                │
                └──→ agent ──(tool call)──→ tools ──(read tool)──→ agent
                       │                      └──(side effect)──→ human_review ──→ agent
                       └──(finalizar)──→ finalize → END

`human_review` pauses with `interrupt()`; the checkpointer keeps the thread so the
conversation resumes later (even from another process) with `Command(resume=...)`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import BaseModel, Field, ValidationError

from soporte_agent import tools as tool_registry
from soporte_agent.backends.base import SupportBackend
from soporte_agent.intent import OUT_OF_SCOPE_MESSAGE, IntentClassifier, KeywordIntentClassifier
from soporte_agent.memory import CaseMemory
from soporte_agent.planners import Planner
from soporte_agent.skills import Skill
from soporte_agent.tools import FinalizarArgs, ToolContext, ToolPolicyError


class AgentState(TypedDict, total=False):
    thread_id: str
    contact_phone: str | None
    document_id: str | None
    identified_document: str | None
    intent: str | None
    messages: list[dict[str, Any]]
    client_id: int | None
    pending_action: dict[str, Any] | None
    steps: int
    status: str
    resolution: str | None
    final_message: str | None
    trace: list[dict[str, Any]]
    next: str


class HumanDecision(BaseModel):
    """What an operator answers to an approval request."""

    action_id: str
    decision: Literal["approve", "edit", "reject"]
    reviewer: str = Field(min_length=2, max_length=80)
    comment: str | None = Field(default=None, max_length=500)
    args: dict[str, Any] | None = Field(default=None, description="Solo para edit: argumentos que cambian")


@dataclass
class AgentDeps:
    planner: Planner
    backend: SupportBackend
    skill: Skill
    memory: CaseMemory
    max_steps: int = 10
    intent_classifier: IntentClassifier | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _event(kind: str, **data: Any) -> dict[str, Any]:
    return {"ts": _now(), "type": kind, **data}


def build_graph(deps: AgentDeps, checkpointer: Any):
    def ctx(state: AgentState) -> ToolContext:
        return ToolContext(backend=deps.backend, skill=deps.skill, memory=deps.memory,
                           thread_id=state["thread_id"], contact_phone=state.get("contact_phone"))

    classifier = deps.intent_classifier or KeywordIntentClassifier()

    def intent_gate_node(state: AgentState) -> dict[str, Any]:
        trace = list(state.get("trace", []))
        text = next(m["text"] for m in state["messages"] if m["role"] == "user")
        try:
            outcome = classifier.classify(text)
        except Exception as exc:  # classifier down: let the agent decide (its skill also filters)
            trace.append(_event("intent_error", classifier=classifier.name, error=f"{type(exc).__name__}: {str(exc)[:300]}"))
            return {"trace": trace, "intent": None, "next": "agent"}
        result = outcome.result
        trace.append(_event("intent", classifier=classifier.name, intent=result.intent, accepted=outcome.accepted,
                            confidence=result.confidence, motivo=result.motivo, latency_ms=outcome.latency_ms,
                            input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens,
                            retries=outcome.retries))
        if outcome.accepted == "fuera_de_alcance":
            return {"trace": trace, "intent": outcome.accepted, "resolution": "fuera_de_alcance",
                    "final_message": OUT_OF_SCOPE_MESSAGE, "next": "finalize"}
        return {"trace": trace, "intent": outcome.accepted, "next": "agent"}

    def agent_node(state: AgentState) -> dict[str, Any]:
        messages, trace = list(state["messages"]), list(state.get("trace", []))
        steps = state.get("steps", 0)
        if steps >= deps.max_steps:
            trace.append(_event("budget_exceeded", steps=steps))
            return {"trace": trace, "resolution": "escalado_humano", "next": "finalize",
                    "final_message": "Tu caso necesita revisión de un asesor; ya lo derivamos."}

        started = time.perf_counter()
        try:
            decision = deps.planner.decide(messages)
        except Exception as exc:  # LLM unavailable: escalate, never invent a result
            trace.append(_event("planner_error", error=f"{type(exc).__name__}: {str(exc)[:300]}"))
            return {"trace": trace, "resolution": "escalado_humano", "next": "finalize",
                    "final_message": "No pude completar el diagnóstico automático. Un asesor va a revisar tu caso."}
        latency_ms = round((time.perf_counter() - started) * 1000, 1)

        messages.append({"role": "model", "call": {"id": decision.call_id, "name": decision.name, "args": decision.args},
                         "raw": decision.raw})
        trace.append(_event("decision", step=steps + 1, planner=deps.planner.name, tool=decision.name,
                            args=decision.args, latency_ms=latency_ms, input_tokens=decision.input_tokens,
                            output_tokens=decision.output_tokens, retries=decision.retries))
        update: dict[str, Any] = {"messages": messages, "trace": trace, "steps": steps + 1}

        if decision.name == "finalizar":
            try:
                final = FinalizarArgs.model_validate(decision.args)
            except ValidationError as exc:
                messages.append({"role": "tool", "call_id": decision.call_id, "name": "finalizar",
                                 "result": tool_registry.validation_error_observation(exc)})
                return {**update, "next": "agent"}
            return {**update, "resolution": final.resolucion, "final_message": final.mensaje, "next": "finalize"}
        return {**update, "next": "tools"}

    def tools_node(state: AgentState) -> dict[str, Any]:
        messages, trace = list(state["messages"]), list(state.get("trace", []))
        call = messages[-1]["call"]
        try:
            args = tool_registry.validate_call(call["name"], call["args"], deps.skill)
            tool_registry.check_client_policy(call["name"], args, state.get("client_id"),
                                              state.get("document_id"), state.get("identified_document"))
        except (ValidationError, ToolPolicyError) as exc:
            observation = tool_registry.validation_error_observation(exc)
            messages.append({"role": "tool", "call_id": call["id"], "name": call["name"], "result": observation})
            trace.append(_event("tool_rejected", tool=call["name"], error=observation["error"]))
            return {"messages": messages, "trace": trace, "next": "agent"}

        if tool_registry.TOOLS[call["name"]].side_effect:
            proposed = args.model_dump()
            pending = {"action_id": f"act-{uuid4().hex[:10]}", "call_id": call["id"], "tool": call["name"],
                       "args": proposed, "args_hash": tool_registry.args_hash(proposed), "proposed_at": _now()}
            trace.append(_event("approval_requested", tool=call["name"], action_id=pending["action_id"], args=proposed))
            return {"pending_action": pending, "trace": trace, "status": "waiting_approval", "next": "human_review"}

        started = time.perf_counter()
        observation = tool_registry.execute(call["name"], args, ctx(state))
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        messages.append({"role": "tool", "call_id": call["id"], "name": call["name"], "result": observation})
        trace.append(_event("tool_call", tool=call["name"], args=call["args"], ok=observation["ok"],
                            error_type=observation.get("error_type"), latency_ms=latency_ms,
                            backend=deps.backend.name))
        update: dict[str, Any] = {"messages": messages, "trace": trace, "next": "agent"}
        if call["name"] == "buscar_cliente" and observation["ok"] and observation["resultado"]["found"]:
            update["client_id"] = observation["resultado"]["cliente"]["client_id"]
            update["identified_document"] = args.document_id
        return update

    def human_review_node(state: AgentState) -> dict[str, Any]:
        pending = state["pending_action"]
        # Nothing before interrupt() has side effects: the node re-runs from the top on resume.
        answer = interrupt({"type": "aprobacion_requerida", "action": pending})
        decision = HumanDecision.model_validate(answer)
        messages, trace = list(state["messages"]), list(state.get("trace", []))
        final_args: dict[str, Any] | None = None

        if decision.action_id != pending["action_id"]:
            observation = {"ok": False, "error_type": "decision_invalida", "error": "La decisión no corresponde a la acción pendiente"}
        elif decision.decision == "reject":
            observation = {"ok": False, "error_type": "rechazado_por_operador",
                           "error": "El operador rechazó la acción", "comentario": decision.comment}
        else:
            final_args = {**pending["args"], **(decision.args or {})} if decision.decision == "edit" else pending["args"]
            try:
                args = tool_registry.validate_call(pending["tool"], final_args, deps.skill)
                tool_registry.check_client_policy(pending["tool"], args, state.get("client_id"),
                                                  state.get("document_id"), state.get("identified_document"))
                started = time.perf_counter()
                observation = tool_registry.execute(pending["tool"], args, ctx(state))
                trace.append(_event("tool_call", tool=pending["tool"], args=final_args, ok=observation["ok"],
                                    error_type=observation.get("error_type"),
                                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                                    backend=deps.backend.name, approved=True))
            except (ValidationError, ToolPolicyError) as exc:
                observation = tool_registry.validation_error_observation(exc)
            observation["decision_humana"] = {"decision": decision.decision, "reviewer": decision.reviewer,
                                              "comentario": decision.comment}

        deps.memory.record_approval(state["thread_id"], pending["action_id"], pending["tool"], pending["args"],
                                    final_args, decision.decision, decision.reviewer, decision.comment)
        trace.append(_event("human_decision", action_id=pending["action_id"], tool=pending["tool"],
                            decision=decision.decision, reviewer=decision.reviewer))
        messages.append({"role": "tool", "call_id": pending["call_id"], "name": pending["tool"], "result": observation})
        return {"messages": messages, "trace": trace, "pending_action": None, "status": "running", "next": "agent"}

    def finalize_node(state: AgentState) -> dict[str, Any]:
        trace = list(state.get("trace", []))
        trace.append(_event("final", resolution=state.get("resolution")))
        deps.memory.upsert_conversation(state["thread_id"], client_id=state.get("client_id"), status="completed",
                                        resolution=state.get("resolution"),
                                        summary=(state.get("final_message") or "")[:300])
        return {"trace": trace, "status": "completed"}

    graph = StateGraph(AgentState)
    graph.add_node("intent_gate", intent_gate_node)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("human_review", human_review_node)
    graph.add_node("finalize", finalize_node)
    graph.add_edge(START, "intent_gate")
    graph.add_conditional_edges("intent_gate", lambda s: s["next"], {"agent": "agent", "finalize": "finalize"})
    graph.add_conditional_edges("agent", lambda s: s["next"], {"tools": "tools", "agent": "agent", "finalize": "finalize"})
    graph.add_conditional_edges("tools", lambda s: s["next"], {"agent": "agent", "human_review": "human_review"})
    graph.add_edge("human_review", "agent")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)
