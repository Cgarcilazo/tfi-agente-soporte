"""Tool registry: what the model sees (name, description, schema) and what the runtime controls
(handler, side effects, policy)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from soporte_agent.backends.base import SupportBackend
from soporte_agent.domain import BackendError, NotSupportedError, Resolution, TicketCategory
from soporte_agent.memory import CaseMemory
from soporte_agent.skills import Skill, search_knowledge


class BuscarClienteArgs(BaseModel):
    document_id: str = Field(pattern=r"^[A-Za-z0-9]{5,20}$", description="Número de documento del titular, sin puntos")


class ClientIdArgs(BaseModel):
    client_id: int = Field(gt=0, description="client_id devuelto por buscar_cliente")


class BuscarBaseArgs(BaseModel):
    consulta: str = Field(min_length=3, max_length=300, description="Pregunta o palabras clave")


class ReiniciarModemArgs(BaseModel):
    client_id: int = Field(gt=0)
    motivo: str = Field(min_length=5, max_length=200, description="Por qué se reinicia, con el dato que lo justifica")


class CrearTicketArgs(BaseModel):
    client_id: int = Field(gt=0)
    categoria: TicketCategory
    descripcion: str = Field(min_length=10, max_length=500, description="Diagnóstico con los datos observados")
    prioridad: Literal["baja", "media", "alta"]


class FinalizarArgs(BaseModel):
    resolucion: Resolution
    mensaje: str = Field(min_length=10, max_length=800, description="Respuesta final para el cliente, en español")


@dataclass
class ToolContext:
    backend: SupportBackend
    skill: Skill
    memory: CaseMemory
    thread_id: str
    contact_phone: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[BaseModel, ToolContext], dict[str, Any]] | None
    side_effect: bool = False

    def json_schema(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return schema


def _buscar_cliente(args: BuscarClienteArgs, ctx: ToolContext) -> dict[str, Any]:
    profile = ctx.backend.get_client(args.document_id)
    if profile is None:
        return {"found": False, "document_id": args.document_id}
    previous = ctx.memory.previous_cases(profile.client_id, exclude_thread=ctx.thread_id)
    return {"found": True, "cliente": profile.model_dump(), "casos_previos": previous}


def _consultar_falla(args: ClientIdArgs, ctx: ToolContext) -> dict[str, Any]:
    return ctx.backend.check_outage(args.client_id, ctx.contact_phone).model_dump()


def _consultar_tickets(args: ClientIdArgs, ctx: ToolContext) -> dict[str, Any]:
    tickets = ctx.backend.get_open_tickets(args.client_id)
    return {"cantidad": len(tickets), "tickets": [t.model_dump() for t in tickets]}


def _consultar_modem(args: ClientIdArgs, ctx: ToolContext) -> dict[str, Any]:
    return ctx.backend.get_modem_status(args.client_id).model_dump()


def _buscar_base(args: BuscarBaseArgs, ctx: ToolContext) -> dict[str, Any]:
    hits = search_knowledge(ctx.skill, args.consulta)
    return {"resultados": hits, "fuente": "skills/diagnostico-conectividad/references/base_conocimiento.md"}


def _reiniciar_modem(args: ReiniciarModemArgs, ctx: ToolContext) -> dict[str, Any]:
    return ctx.backend.restart_modem(args.client_id, args.motivo).model_dump()


def _crear_ticket(args: CrearTicketArgs, ctx: ToolContext) -> dict[str, Any]:
    return ctx.backend.create_ticket(args.client_id, args.categoria, args.descripcion, args.prioridad).model_dump()


TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in [
    ToolSpec("buscar_cliente", "Busca al cliente por número de documento. Devuelve found=false si no existe, y los casos previos atendidos por este agente.", BuscarClienteArgs, _buscar_cliente),
    ToolSpec("consultar_falla_masiva", "Indica si el cliente está afectado por una falla masiva abierta (incidente de red o alarma de Krill).", ClientIdArgs, _consultar_falla),
    ToolSpec("consultar_tickets_abiertos", "Lista los tickets de soporte técnico abiertos del cliente.", ClientIdArgs, _consultar_tickets),
    ToolSpec("consultar_estado_modem", "Estado del módem (ONU) según Krill: online, los, dying_gasp, offline o not_provisioned; potencia óptica rx y minutos desde el último reinicio.", ClientIdArgs, _consultar_modem),
    ToolSpec("buscar_base_conocimiento", "Busca en la base de conocimiento de soporte (clave WiFi, luces del módem, reinicio manual, pagos). No consulta la cuenta del cliente.", BuscarBaseArgs, _buscar_base),
    ToolSpec("reiniciar_modem", "Reinicia remotamente el módem del cliente. Acción con efecto: requiere aprobación de un operador.", ReiniciarModemArgs, _reiniciar_modem, side_effect=True),
    ToolSpec("crear_ticket", "Crea un ticket de soporte técnico con visita. Acción con efecto: requiere aprobación de un operador.", CrearTicketArgs, _crear_ticket, side_effect=True),
    ToolSpec("finalizar", "Termina la conversación con la resolución y el mensaje final para el cliente. Llamala una sola vez, al final.", FinalizarArgs, None),
]}


class ToolPolicyError(ValueError):
    """The call is valid by schema but the runtime does not allow it."""


def tools_for_skill(skill: Skill) -> list[ToolSpec]:
    unknown = set(skill.allowed_tools) - set(TOOLS)
    if unknown:
        raise ValueError(f"La skill declara tools inexistentes: {sorted(unknown)}")
    return [TOOLS[name] for name in skill.allowed_tools]


def validate_call(name: str, args: dict[str, Any], skill: Skill) -> BaseModel:
    """Registry + availability + schema validation. Raises ToolPolicyError or ValidationError."""
    if name not in TOOLS:
        raise ToolPolicyError(f"La tool {name!r} no existe")
    if name not in skill.allowed_tools:
        raise ToolPolicyError(f"La skill {skill.name} no habilita la tool {name!r}")
    return TOOLS[name].args_model.model_validate(args)


def check_client_policy(name: str, args: BaseModel, identified_client_id: int | None,
                        expected_document: str | None = None, identified_document: str | None = None) -> None:
    """One conversation, one client. The text of the message never changes who that client is.

    - buscar_cliente: if the form gave a document, only that one; once a client is identified, no other.
    - Any tool with client_id (reads and actions): only the identified client.
    """
    if name == "buscar_cliente":
        document = getattr(args, "document_id", None)
        if expected_document and document != expected_document:
            raise ToolPolicyError(f"Solo se puede consultar el documento del titular de esta conversación ({expected_document})")
        if identified_document and document != identified_document:
            raise ToolPolicyError("El cliente de esta conversación ya está identificado; no se puede consultar otro documento")
        return
    if "client_id" not in TOOLS[name].args_model.model_fields:
        return
    target = getattr(args, "client_id", None)
    if identified_client_id is None:
        raise ToolPolicyError("No hay un cliente identificado con buscar_cliente en esta conversación")
    if target != identified_client_id:
        raise ToolPolicyError(f"La llamada apunta al cliente {target}, pero el cliente identificado es {identified_client_id}")


def execute(name: str, args: BaseModel, ctx: ToolContext) -> dict[str, Any]:
    """Runs the handler and turns failures into an observation the model can read."""
    spec = TOOLS[name]
    try:
        return {"ok": True, "resultado": spec.handler(args, ctx)}
    except NotSupportedError as exc:
        return {"ok": False, "error_type": "no_disponible", "error": str(exc)}
    except BackendError as exc:
        return {"ok": False, "error_type": "fuente_no_disponible", "error": str(exc)}
    except Exception as exc:  # unexpected payload or bug: an observation, never a crash mid-action
        return {"ok": False, "error_type": "error_interno", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def validation_error_observation(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, ValidationError):
        details = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
        return {"ok": False, "error_type": "argumentos_invalidos", "error": "; ".join(details)}
    return {"ok": False, "error_type": "politica", "error": str(exc)}


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
