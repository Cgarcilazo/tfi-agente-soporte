"""Optional adapter to the real sysbrazo API.

Endpoints (sysbrazo `routes/api.php`):
- GET  /api/botmaker/client/by-document?document_id=      Basic Auth fibrazochat|botmaker
- GET  /api/botmaker/client/check-incidents               Basic Auth botmaker (document_id + phone_number)
- GET  SYSBRAZO_ONU_STATUS_PATH (internal route, configured per environment) ONU state and optical power from Krill
- GET  /api/botmaker/client/{clientId}/tickets            Basic Auth fibrazochat|botmaker
- POST /api/botmaker/technical_support/create-ticket      Basic Auth botmaker|portal, step.ticket_data = StepKey
- POST /api/portal/technical_support/reboot-cpe/{id}      Only with a portal session JWT of the client

Writes are dry-run unless SYSBRAZO_ALLOW_WRITES=true: the adapter reports what it would
send and does not touch sysbrazo.
"""
from __future__ import annotations

from typing import Any

import httpx

from soporte_agent.domain import (
    TICKET_CATEGORIES,
    ActionResult,
    BackendError,
    ClientProfile,
    ModemStatus,
    NotSupportedError,
    OutageStatus,
    PowerReading,
    Ticket,
)

OPEN_HINTS = ("abiert", "open", "nuevo", "new", "progreso", "progress", "pendiente", "asignad")


def _map_modem_state(raw: str | None) -> str:
    state = (raw or "").lower()
    if "los" in state:
        return "los"
    if "dying" in state or "power" in state:
        return "dying_gasp"
    if state in {"online", "working", "up", "active"}:
        return "online"
    return "offline"


class SysbrazoBackend:
    name = "sysbrazo"

    def __init__(
        self,
        base_url: str,
        bot_user: str | None,
        bot_password: str | None,
        portal_token: str | None = None,
        allow_writes: bool = False,
        timeout_seconds: float = 15.0,
        onu_status_path: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        if not bot_user or not bot_password:
            raise NotSupportedError("BACKEND=sysbrazo requiere SYSBRAZO_BOT_USER y SYSBRAZO_BOT_PASSWORD")
        self.allow_writes = allow_writes
        self.onu_status_path = onu_status_path
        self.portal_token = portal_token
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            auth=(bot_user, bot_password),
            timeout=timeout_seconds,
            headers={"Accept": "application/json"},
            transport=transport,
        )
        self._documents: dict[int, str] = {}

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise BackendError(f"sysbrazo no responde: {type(exc).__name__}") from exc
        if response.status_code >= 500:
            raise BackendError(f"sysbrazo respondió {response.status_code} en {path}")
        if response.status_code in (401, 403):
            raise BackendError(f"sysbrazo rechazó las credenciales ({response.status_code}) en {path}")
        return response

    def get_client(self, document_id: str) -> ClientProfile | None:
        response = self._request("GET", "/api/botmaker/client/by-document", params={"document_id": document_id})
        if response.status_code == 404:
            return None
        if response.status_code == 422:
            raise BackendError(f"documento inválido para sysbrazo: {response.json()}")
        rows = response.json().get("data") or []
        if not rows:
            return None
        row = rows[0]
        internet_status = str(row.get("internet_status") or row.get("client_status") or "desconocido")
        suspended_days = int(row.get("suspended_days") or 0)
        self._documents[int(row["id"])] = document_id
        balance = row.get("balance")
        balance_days = balance.get("days") if isinstance(balance, dict) else None
        return ClientProfile(
            client_id=int(row["id"]),
            document_id=document_id,
            full_name=row.get("full_name") or f"{row.get('first_name', '')} {row.get('last_name', '')}".strip(),
            city=row.get("city"),
            internet_plan=row.get("internet_plan") or None,
            internet_status=internet_status,
            suspended="suspend" in internet_status.lower() or suspended_days > 0,
            suspended_days=suspended_days,
            balance_days=balance_days if isinstance(balance_days, int) else None,
        )

    def check_outage(self, client_id: int, contact_phone: str | None = None) -> OutageStatus:
        document_id = self._documents.get(client_id)
        if document_id is None:
            raise BackendError("primero hay que buscar al cliente por documento")
        if not contact_phone:
            raise NotSupportedError("sysbrazo exige el teléfono de contacto para consultar incidentes")
        response = self._request(
            "GET",
            "/api/botmaker/client/check-incidents",
            params={"document_id": document_id, "phone_number": contact_phone},
        )
        body = response.json()
        return OutageStatus(
            affected=bool(body.get("affected")),
            incident_type=body.get("incident_type"),
            message=body.get("incident_message") or body.get("message"),
            eta=None,
        )

    def get_modem_status(self, client_id: int) -> ModemStatus:
        if not self.onu_status_path or "{client_id}" not in self.onu_status_path:
            raise NotSupportedError("Configurá SYSBRAZO_ONU_STATUS_PATH (con {client_id}) para consultar el estado del módem en sysbrazo")
        response = self._request("GET", self.onu_status_path.format(client_id=client_id))
        if response.status_code == 404:
            return ModemStatus(state="not_provisioned")
        body = response.json()
        rx = body.get("rxPower") or {}
        return ModemStatus(
            state=_map_modem_state(body.get("state")),
            rx_power=PowerReading(value=rx.get("value"), status=rx.get("status")),
            uptime=body.get("uptime"),
            last_reboot_minutes_ago=None,
        )

    def get_open_tickets(self, client_id: int) -> list[Ticket]:
        response = self._request("GET", f"/api/botmaker/client/{client_id}/tickets")
        if response.status_code == 404:
            return []
        body = response.json()
        rows = body.get("data", body) if isinstance(body, dict) else body
        tickets = []
        for row in rows if isinstance(rows, list) else []:
            status = str(row.get("status") or row.get("stage") or row.get("state") or "")
            if not any(hint in status.lower() for hint in OPEN_HINTS):
                continue
            tickets.append(Ticket(
                ticket_id=str(row.get("id") or row.get("ticket_ref") or row.get("redmine_id") or "?"),
                category=str(row.get("category") or row.get("name") or row.get("subject") or "soporte"),
                status=status,
                created_at=row.get("created_at"),
                description=row.get("description"),
            ))
        return tickets

    def restart_modem(self, client_id: int, reason: str) -> ActionResult:
        if not self.portal_token:
            raise NotSupportedError("el reinicio remoto en sysbrazo requiere la sesión de portal del cliente (SYSBRAZO_PORTAL_TOKEN)")
        path = f"/api/portal/technical_support/reboot-cpe/{client_id}"
        if not self.allow_writes:
            return ActionResult(ok=True, detail=f"Simulado (SYSBRAZO_ALLOW_WRITES=false): POST {path}", dry_run=True)
        # auth=None: the client-level Basic Auth would replace the portal session Bearer token.
        response = self._request("POST", path, auth=None, headers={"Authorization": f"Bearer {self.portal_token}"})
        if response.status_code >= 400:
            return ActionResult(ok=False, detail=f"sysbrazo rechazó el reinicio ({response.status_code})")
        return ActionResult(ok=True, detail="Reinicio remoto solicitado a sysbrazo.")

    def create_ticket(self, client_id: int, category: str, description: str, priority: str) -> ActionResult:
        step_key = TICKET_CATEGORIES.get(category)
        if step_key is None:
            raise BackendError(f"categoría de ticket desconocida: {category}")
        payload = {
            "clientId": client_id,
            "step": {
                "ticket_data": step_key,
                "step_name": "agente_soporte_ia",
                "status": "failed",
                "details": {"descripcion": description, "prioridad": priority, "origen": "agente_tfi"},
            },
        }
        if not self.allow_writes:
            return ActionResult(ok=True, detail=f"Simulado (SYSBRAZO_ALLOW_WRITES=false): ticket {step_key}", dry_run=True)
        response = self._request("POST", "/api/botmaker/technical_support/create-ticket", json=payload)
        if response.status_code >= 400:
            return ActionResult(ok=False, detail=f"sysbrazo rechazó el ticket ({response.status_code})")
        body = response.json() if response.content else {}
        reference = body.get("ticket_id") or body.get("ticket_ref") if isinstance(body, dict) else None
        return ActionResult(ok=True, detail=f"Ticket {step_key} creado en sysbrazo.", reference=reference and str(reference))
