"""Domain models shared by tools, backends and the agent.

Field names and ticket categories follow sysbrazo: ticket categories map to
`AutoDiagnosticMessageStepKey` and optical power uses Krill's ok/warning/critical.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ModemState = Literal["online", "offline", "los", "dying_gasp", "not_provisioned"]
PowerStatus = Literal["ok", "warning", "critical"]

# Agent ticket category -> sysbrazo AutoDiagnosticMessageStepKey
TICKET_CATEGORIES: dict[str, str] = {
    "sin_navegacion": "TICKET_SYNC",
    "sin_potencia_losi": "TICKET_NO_DAMAGE_VISIBLE_LOSI",
    "senal_degradada": "TICKET_NO_DAMAGE_VISIBLE",
    "corte_drop_externo": "TICKET_EXTERNAL",
    "corte_drop_interno": "TICKET_INTERNAL",
}
TicketCategory = Literal[
    "sin_navegacion",
    "sin_potencia_losi",
    "senal_degradada",
    "corte_drop_externo",
    "corte_drop_interno",
]

Resolution = Literal[
    "falla_masiva",
    "suspendido_pago",
    "reinicio_modem",
    "ticket_creado",
    "ticket_existente",
    "verificar_energia",
    "cliente_no_encontrado",
    "consulta_resuelta",
    "datos_insuficientes",
    "escalado_humano",
    "fuera_de_alcance",
]

# Intent gate before the agent (semantic router).
Intent = Literal["sin_servicio", "consulta_soporte", "fuera_de_alcance"]


class BackendError(RuntimeError):
    """The backend could not answer (network, 5xx, timeout). Not the same as 'not found'."""


class NotSupportedError(BackendError):
    """The backend does not offer this operation with the current configuration."""


class ClientProfile(BaseModel):
    client_id: int
    document_id: str
    full_name: str
    city: str | None = None
    internet_plan: str | None = None
    internet_status: str = Field(description="Estado del servicio de internet, p. ej. Activo o Suspendido")
    suspended: bool = False
    suspended_days: int = 0
    balance_days: int | None = Field(default=None, description="Días de servicio que cubre el saldo")


class OutageStatus(BaseModel):
    affected: bool
    incident_type: str | None = None
    message: str | None = None
    eta: str | None = None


class PowerReading(BaseModel):
    value: float | None = None
    status: PowerStatus | None = None


class ModemStatus(BaseModel):
    state: ModemState
    rx_power: PowerReading = Field(default_factory=PowerReading)
    uptime: str | None = None
    last_reboot_minutes_ago: int | None = None


class Ticket(BaseModel):
    ticket_id: str
    category: str
    status: str
    created_at: str | None = None
    description: str | None = None


class ActionResult(BaseModel):
    ok: bool
    detail: str
    reference: str | None = None
    dry_run: bool = False
