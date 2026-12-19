"""Application service: builds the agent and exposes start / decide / view. Used by the API and the evals."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from soporte_agent.agent import AgentDeps, HumanDecision, build_graph
from soporte_agent.backends import build_backend
from soporte_agent.backends.base import SupportBackend
from soporte_agent.config import Settings, get_settings
from soporte_agent.intent import GeminiIntentClassifier, IntentClassifier, KeywordIntentClassifier
from soporte_agent.memory import CaseMemory
from soporte_agent.planners import GeminiPlanner, Planner, ScriptedPlanner
from soporte_agent.skills import load_skill
from soporte_agent.tools import tools_for_skill


class ConversationNotFound(LookupError):
    pass


class DecisionConflict(ValueError):
    """The decision does not match the pending action (stale or already decided)."""


def build_planner(settings: Settings, system_prompt: str, tools: list) -> Planner:
    if settings.resolved_planner() == "gemini":
        if not settings.gemini_api_key:
            raise RuntimeError("PLANNER=gemini requiere GEMINI_API_KEY")
        return GeminiPlanner(settings.gemini_api_key.get_secret_value(), settings.gemini_model,
                             system_prompt, tools, settings.llm_max_retries)
    return ScriptedPlanner()


def build_intent_classifier(settings: Settings) -> IntentClassifier:
    if settings.resolved_planner() == "gemini" and settings.gemini_api_key:
        return GeminiIntentClassifier(settings.gemini_api_key.get_secret_value(), settings.gemini_model,
                                      settings.llm_max_retries)
    return KeywordIntentClassifier()


class SupportAgentService:
    def __init__(self, settings: Settings | None = None, backend: SupportBackend | None = None,
                 planner: Planner | None = None, data_dir: Path | None = None,
                 intent_classifier: IntentClassifier | None = None):
        self.settings = settings or get_settings()
        self.data_dir = Path(data_dir or self.settings.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "traces").mkdir(exist_ok=True)
        self.skill = load_skill(self.settings.skill_dir)
        tools = tools_for_skill(self.skill)
        self.backend = backend or build_backend(self.settings)
        self.planner = planner or build_planner(self.settings, self.skill.system_prompt(), tools)
        # A custom planner (tests) keeps the offline classifier unless one is given.
        self.intent_classifier = intent_classifier or (
            KeywordIntentClassifier() if planner is not None else build_intent_classifier(self.settings))
        self.memory = CaseMemory(self.data_dir / "memory.sqlite")
        self._thread_locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._conn = sqlite3.connect(str(self.data_dir / "checkpoints.sqlite"), check_same_thread=False)
        self.checkpointer = SqliteSaver(self._conn)
        self.graph = build_graph(
            AgentDeps(planner=self.planner, backend=self.backend, skill=self.skill, memory=self.memory,
                      max_steps=self.settings.max_steps, intent_classifier=self.intent_classifier),
            self.checkpointer,
        )

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    def start(self, message: str, document_id: str | None = None, contact_phone: str | None = None) -> dict[str, Any]:
        thread_id = f"conv-{uuid4().hex[:12]}"
        text = message.strip()
        document_id = document_id.strip() if document_id else None
        if document_id:
            text += f"\n\nDocumento del titular: {document_id}"
        self.memory.upsert_conversation(thread_id, document_id=document_id, status="running")
        initial = {"thread_id": thread_id, "contact_phone": contact_phone, "document_id": document_id,
                   "identified_document": None, "intent": None, "client_id": None, "pending_action": None,
                   "messages": [{"role": "user", "text": text}], "steps": 0, "status": "running", "trace": [],
                   "resolution": None, "final_message": None}
        self.graph.invoke(initial, self._config(thread_id))
        return self._after_run(thread_id)

    def _lock_for(self, thread_id: str) -> threading.Lock:
        with self._locks_guard:
            return self._thread_locks.setdefault(thread_id, threading.Lock())

    def decide(self, thread_id: str, decision: HumanDecision) -> dict[str, Any]:
        # One decision at a time per conversation: a second concurrent approval finds
        # the action already decided and gets a conflict instead of executing it again.
        with self._lock_for(thread_id):
            view = self.view(thread_id)
            pending = view["pending_action"]
            if view["status"] != "waiting_approval" or pending is None:
                raise DecisionConflict("La conversación no tiene una acción pendiente de aprobación")
            if decision.action_id != pending["action_id"]:
                raise DecisionConflict("La decisión corresponde a otra acción (action_id distinto)")
            self.graph.invoke(Command(resume=decision.model_dump()), self._config(thread_id))
            return self._after_run(thread_id)

    def view(self, thread_id: str) -> dict[str, Any]:
        snapshot = self.graph.get_state(self._config(thread_id))
        state = snapshot.values
        if not state:
            raise ConversationNotFound(thread_id)
        waiting = "human_review" in (snapshot.next or ())
        trace = state.get("trace", [])
        return {
            "thread_id": thread_id,
            "status": "waiting_approval" if waiting else state.get("status", "running"),
            "client_id": state.get("client_id"),
            "intent": state.get("intent"),
            "pending_action": state.get("pending_action") if waiting else None,
            "resolution": state.get("resolution"),
            "final_message": state.get("final_message"),
            "timeline": _timeline(state.get("messages", [])),
            "metrics": _metrics(trace),
            "trace": trace,
            "approvals": self.memory.approvals(thread_id),
        }

    def _after_run(self, thread_id: str) -> dict[str, Any]:
        view = self.view(thread_id)
        self.memory.upsert_conversation(thread_id, status=view["status"], client_id=view["client_id"],
                                        resolution=view["resolution"])
        path = self.data_dir / "traces" / f"{thread_id}.jsonl"
        path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in view["trace"]), encoding="utf-8")
        return view

    def pending(self) -> list[dict[str, Any]]:
        return self.memory.conversations(status="waiting_approval")

    def pending_approvals(self, tools: list[str] | None = None, priorities: list[str] | None = None,
                          categories: list[str] | None = None, document_id: str | None = None) -> dict[str, Any]:
        """Operator queue: pending actions with filters, counts before filtering, and priority order."""
        items = []
        for conv in self.pending():
            try:
                view = self.view(conv["thread_id"])
            except ConversationNotFound:
                continue
            action = view["pending_action"]
            if not action:
                continue
            args = action["args"]
            items.append({
                "thread_id": conv["thread_id"],
                "document_id": conv["document_id"],
                "client_id": view["client_id"],
                "action_id": action["action_id"],
                "tool": action["tool"],
                "categoria": args.get("categoria"),
                "prioridad": args.get("prioridad") or DEFAULT_PRIORITY.get(action["tool"], "media"),
                "args": args,
                "proposed_at": action["proposed_at"],
            })

        counts = {
            "por_tipo": _count(items, "tool"),
            "por_prioridad": _count(items, "prioridad"),
            "por_categoria": _count([i for i in items if i["categoria"]], "categoria"),
        }
        filtered = [
            i for i in items
            if (not tools or i["tool"] in tools)
            and (not priorities or i["prioridad"] in priorities)
            and (not categories or i["categoria"] in categories)
            and (not document_id or (i["document_id"] or "").startswith(document_id))
        ]
        filtered.sort(key=lambda i: (PRIORITY_RANK.get(i["prioridad"], 1), i["proposed_at"]))
        return {"total": len(items), "items": filtered, "counts": counts}


# Restarts have no priority argument: they are quick, reversible actions and rank as "media".
DEFAULT_PRIORITY = {"reiniciar_modem": "media"}
PRIORITY_RANK = {"alta": 0, "media": 1, "baja": 2}


def _count(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        counts[item[key]] = counts.get(item[key], 0) + 1
    return counts


def _timeline(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for m in messages:
        if m["role"] == "user":
            rows.append({"role": "user", "text": m["text"]})
        elif m["role"] == "model":
            rows.append({"role": "agent", "tool": m["call"]["name"], "args": m["call"]["args"]})
        else:
            rows.append({"role": "tool", "tool": m["name"], "result": m["result"]})
    return rows


def _metrics(trace: list[dict[str, Any]]) -> dict[str, Any]:
    decisions = [e for e in trace if e["type"] in ("decision", "intent")]
    tool_calls = [e for e in trace if e["type"] == "tool_call"]
    return {
        "steps": sum(1 for e in trace if e["type"] == "decision"),
        "tools_called": [e["tool"] for e in tool_calls],
        "tool_errors": sum(1 for e in tool_calls if not e.get("ok")),
        "rejected_calls": sum(1 for e in trace if e["type"] == "tool_rejected"),
        "llm_latency_ms": round(sum(e.get("latency_ms", 0) for e in decisions), 1),
        "tool_latency_ms": round(sum(e.get("latency_ms", 0) for e in tool_calls), 1),
        "input_tokens": sum(e.get("input_tokens", 0) for e in decisions),
        "output_tokens": sum(e.get("output_tokens", 0) for e in decisions),
        "llm_retries": sum(e.get("retries", 0) for e in decisions),
        "planner_errors": sum(1 for e in trace if e["type"] == "planner_error"),
    }
