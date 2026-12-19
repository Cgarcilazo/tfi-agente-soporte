"""Planners decide the next step: which tool to call (or `finalizar`) given the conversation.

- GeminiPlanner: the real agent. Gemini function calling over the skill's tools.
- ScriptedPlanner: the skill procedure written as code. Used by tests and CI without API keys,
  and as a reference policy in the evaluation. It is not the agent under evaluation.

Conversation messages are plain dicts (serializable by the checkpointer):
    {"role": "user", "text": str}
    {"role": "model", "call": {"id", "name", "args"}, "raw": str | None}
    {"role": "tool", "call_id": str, "name": str, "result": dict}
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import uuid4

from soporte_agent.tools import ToolSpec


@dataclass
class Decision:
    name: str
    args: dict[str, Any]
    raw: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    retries: int = 0
    call_id: str = field(default_factory=lambda: uuid4().hex[:8])


class Planner(Protocol):
    name: str

    def decide(self, messages: list[dict[str, Any]]) -> Decision: ...


# --------------------------------------------------------------------------- scripted

DOCUMENT_RE = re.compile(r"\b(\d{6,12})\b")
HOLDER_DOCUMENT_RE = re.compile(r"Documento del titular: ([A-Za-z0-9]{5,20})")


def _tool_results(messages: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {m["name"]: m["result"] for m in messages if m["role"] == "tool"}


def _final(resolution: str, message: str) -> Decision:
    return Decision("finalizar", {"resolucion": resolution, "mensaje": message})


class ScriptedPlanner:
    """Deterministic version of the procedure in skills/diagnostico-conectividad/SKILL.md."""

    name = "scripted"

    def decide(self, messages: list[dict[str, Any]]) -> Decision:
        user_text = next(m["text"] for m in messages if m["role"] == "user")
        results = _tool_results(messages)
        last = messages[-1]

        # After a human decision on an action with side effects.
        if last["role"] == "tool" and last["name"] in ("reiniciar_modem", "crear_ticket"):
            result = last["result"]
            if result.get("error_type") == "rechazado_por_operador":
                return _final("escalado_humano", "Un asesor va a revisar tu caso y te contactará para continuar.")
            action = result.get("resultado") or {}
            if result.get("ok") and action.get("ok"):
                if last["name"] == "reiniciar_modem":
                    return _final("reinicio_modem", "Reiniciamos tu módem de forma remota. En unos 3 minutos deberías volver a navegar; si no, escribinos de nuevo.")
                ref = action.get("reference") or ""
                return _final("ticket_creado", f"Abrimos el ticket {ref} y un técnico va a revisar tu conexión. Te avisaremos la fecha de la visita.".replace("ticket  y", "ticket y"))
            return _final("escalado_humano", "No pudimos completar la acción. Un asesor va a revisar tu caso.")

        # Same rules as the offline intent gate, so both agree on what is a how-to question.
        from soporte_agent.intent import KeywordIntentClassifier

        wants_kb = KeywordIntentClassifier().classify(user_text).accepted == "consulta_soporte"
        if wants_kb:
            if "buscar_base_conocimiento" not in results:
                return Decision("buscar_base_conocimiento", {"consulta": user_text[:300]})
            hits = (results["buscar_base_conocimiento"].get("resultado") or {}).get("resultados") or []
            if hits:
                return _final("consulta_resuelta", hits[0]["contenido"])
            return _final("escalado_humano", "No encontré información sobre tu consulta. Un asesor te va a responder.")

        # The form document wins over any number written in the message.
        match = HOLDER_DOCUMENT_RE.search(user_text) or DOCUMENT_RE.search(user_text)
        if "buscar_cliente" not in results:
            if not match:
                return _final("datos_insuficientes", "Para revisar tu conexión necesito el número de documento del titular del servicio.")
            return Decision("buscar_cliente", {"document_id": match.group(1)})

        lookup = results["buscar_cliente"]
        if not lookup.get("ok"):
            return _final("escalado_humano", "No pude consultar tu cuenta en este momento. Un asesor va a revisar tu caso.")
        if not lookup["resultado"]["found"]:
            return _final("cliente_no_encontrado", "No encontré un servicio con ese documento. ¿Podés verificar el número?")
        client = lookup["resultado"]["cliente"]
        client_id = client["client_id"]

        if client["suspended"]:
            return _final("suspendido_pago", f"Tu servicio está suspendido por falta de pago hace {client['suspended_days']} días. Se reactiva unos minutos después de recargar desde el portal.")

        if "consultar_tickets_abiertos" not in results:
            return Decision("consultar_tickets_abiertos", {"client_id": client_id})
        tickets = (results["consultar_tickets_abiertos"].get("resultado") or {}).get("tickets") or []
        if tickets:
            t = tickets[0]
            return _final("ticket_existente", f"Ya tenés el ticket {t['ticket_id']} en estado {t['status']}: {t.get('description') or 'en revisión'}")

        if "consultar_falla_masiva" not in results:
            return Decision("consultar_falla_masiva", {"client_id": client_id})
        outage = results["consultar_falla_masiva"].get("resultado") or {}
        if outage.get("affected"):
            eta = f" Estimamos restablecerlo {outage['eta']}." if outage.get("eta") else ""
            return _final("falla_masiva", f"{outage.get('message') or 'Hay una falla en tu zona.'}{eta}")

        if "consultar_estado_modem" not in results:
            return Decision("consultar_estado_modem", {"client_id": client_id})
        modem_obs = results["consultar_estado_modem"]
        if not modem_obs.get("ok"):
            return _final("escalado_humano", "No pude revisar tu módem en este momento. Un asesor va a revisar tu caso.")
        modem = modem_obs["resultado"]
        state, rx = modem["state"], (modem.get("rx_power") or {}).get("status")

        if state == "dying_gasp":
            return _final("verificar_energia", "Tu módem reporta que se quedó sin energía. Revisá que esté enchufado y que haya luz en tu casa; al encenderlo vuelve a conectarse.")
        if state == "los":
            return Decision("crear_ticket", {"client_id": client_id, "categoria": "sin_potencia_losi", "prioridad": "alta",
                                             "descripcion": "Módem en LOS: no llega señal óptica. Posible corte o daño de fibra."})
        if state == "online" and rx == "critical":
            return Decision("crear_ticket", {"client_id": client_id, "categoria": "senal_degradada", "prioridad": "media",
                                             "descripcion": f"Módem en línea con potencia rx crítica ({(modem.get('rx_power') or {}).get('value')} dBm)."})
        if state == "online":
            recent = modem.get("last_reboot_minutes_ago")
            if recent is not None and recent < 60:
                return Decision("crear_ticket", {"client_id": client_id, "categoria": "sin_navegacion", "prioridad": "media",
                                                 "descripcion": f"Sin navegación con módem en línea; ya se reinició hace {recent} minutos."})
            return Decision("reiniciar_modem", {"client_id": client_id, "motivo": "Módem en línea con potencia normal y sin navegación."})
        return Decision("crear_ticket", {"client_id": client_id, "categoria": "sin_navegacion", "prioridad": "media",
                                         "descripcion": f"Módem en estado {state}; requiere diagnóstico técnico."})


# --------------------------------------------------------------------------- gemini

RETRY_HINT = re.compile(r"retry in ([\d.]+)s", re.IGNORECASE)


def retry_delay(exc: Exception) -> float | None:
    text = str(exc)
    if not any(code in text for code in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE")):
        return None
    match = RETRY_HINT.search(text)
    return min(float(match.group(1)) + 1.0, 65.0) if match else 20.0


class GeminiPlanner:
    """Gemini function calling. `mode=ANY` forces a tool call every turn; `finalizar` ends."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, system_prompt: str, tools: list[ToolSpec], max_retries: int = 4):
        from google import genai
        from google.genai import types

        self._types = types
        self.model = model
        self.max_retries = max_retries
        self._client = genai.Client(api_key=api_key)
        self._config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.0,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.json_schema())
                for t in tools
            ])],
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
        )

    def _contents(self, messages: list[dict[str, Any]]) -> list[Any]:
        types = self._types
        contents = []
        for m in messages:
            if m["role"] == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=m["text"])]))
            elif m["role"] == "model":
                if m.get("raw"):
                    contents.append(types.Content.model_validate_json(m["raw"]))
                else:
                    call = m["call"]
                    contents.append(types.Content(role="model", parts=[
                        types.Part(function_call=types.FunctionCall(name=call["name"], args=call["args"]))
                    ]))
            elif m["role"] == "tool":
                contents.append(types.Content(role="user", parts=[
                    types.Part.from_function_response(name=m["name"], response=m["result"])
                ]))
        return contents

    def decide(self, messages: list[dict[str, Any]]) -> Decision:
        contents = self._contents(messages)
        retries = 0
        while True:
            try:
                response = self._client.models.generate_content(model=self.model, contents=contents, config=self._config)
                break
            except Exception as exc:
                wait = retry_delay(exc)
                if wait is None or retries >= self.max_retries:
                    raise
                retries += 1
                time.sleep(wait)

        candidate = response.candidates[0] if response.candidates else None
        content = candidate.content if candidate else None
        parts = list(content.parts or []) if content else []
        call_index = next((i for i, p in enumerate(parts) if p.function_call), None)
        usage = response.usage_metadata
        tokens_in = int(getattr(usage, "prompt_token_count", 0) or 0)
        tokens_out = int(getattr(usage, "candidates_token_count", 0) or 0)

        if call_index is None:
            text = (response.text or "").strip() or "No pude decidir el próximo paso."
            return Decision("finalizar", {"resolucion": "escalado_humano", "mensaje": text[:800]},
                            input_tokens=tokens_in, output_tokens=tokens_out, retries=retries)

        # One action per turn: keep the first call (with its thought signature) and drop parallel calls,
        # so the next request has exactly one function response for one function call.
        kept = [p for i, p in enumerate(parts) if p.function_call is None or i == call_index]
        raw = self._types.Content(role="model", parts=kept).model_dump_json(exclude_none=True)
        call = parts[call_index].function_call
        return Decision(call.name, dict(call.args or {}), raw=raw,
                        input_tokens=tokens_in, output_tokens=tokens_out, retries=retries)
