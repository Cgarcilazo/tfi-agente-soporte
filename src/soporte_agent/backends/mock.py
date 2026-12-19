"""In-memory sysbrazo mock over synthetic data. Shared by tests and the MCP server."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from uuid import uuid4

from soporte_agent.domain import (
    TICKET_CATEGORIES,
    ActionResult,
    BackendError,
    ClientProfile,
    ModemStatus,
    OutageStatus,
    Ticket,
)

CLOSED_TICKET_STATUSES = {"cerrado", "resuelto", "cancelado"}


class MockBackend:
    """Behaves like the sysbrazo bot API, with state kept in memory.

    `fail_operations` lets tests simulate an unreachable source for a given operation.
    """

    name = "mock"

    def __init__(self, data_path: Path, fail_operations: set[str] | None = None):
        self._data = json.loads(Path(data_path).read_text(encoding="utf-8"))
        self._lock = Lock()
        self.fail_operations = set(fail_operations or ())
        self.calls: list[str] = []

    def _guard(self, operation: str) -> None:
        self.calls.append(operation)
        if operation in self.fail_operations:
            raise BackendError(f"sysbrazo mock no responde ({operation})")

    def _client_row(self, client_id: int) -> dict:
        row = next((c for c in self._data["clients"] if c["client_id"] == client_id), None)
        if row is None:
            raise BackendError(f"client_id {client_id} inexistente en el mock")
        return row

    def get_client(self, document_id: str) -> ClientProfile | None:
        self._guard("get_client")
        row = next((c for c in self._data["clients"] if c["document_id"] == document_id), None)
        if row is None:
            return None
        return ClientProfile(
            client_id=row["client_id"],
            document_id=row["document_id"],
            full_name=row["full_name"],
            city=row["city"],
            internet_plan=row["internet_plan"],
            internet_status=row["internet_status"],
            suspended=row["internet_status"].lower().startswith("suspend"),
            suspended_days=row["suspended_days"],
            balance_days=row["balance_days"],
        )

    def check_outage(self, client_id: int, contact_phone: str | None = None) -> OutageStatus:
        self._guard("check_outage")
        city = self._client_row(client_id)["city"]
        incident = next(
            (i for i in self._data["incidents"] if i["status"] == "open" and city in i["cities"]),
            None,
        )
        if incident is None:
            return OutageStatus(affected=False)
        return OutageStatus(
            affected=True,
            incident_type=incident["type"],
            message=incident["message"],
            eta=incident.get("eta"),
        )

    def get_modem_status(self, client_id: int) -> ModemStatus:
        self._guard("get_modem_status")
        return ModemStatus.model_validate(self._client_row(client_id)["modem"])

    def get_open_tickets(self, client_id: int) -> list[Ticket]:
        self._guard("get_open_tickets")
        return [
            Ticket.model_validate({k: v for k, v in t.items() if k != "client_id"})
            for t in self._data["tickets"]
            if t["client_id"] == client_id and t["status"] not in CLOSED_TICKET_STATUSES
        ]

    def restart_modem(self, client_id: int, reason: str) -> ActionResult:
        self._guard("restart_modem")
        with self._lock:
            modem = self._client_row(client_id)["modem"]
            if modem["state"] != "online":
                return ActionResult(ok=False, detail=f"El módem no está en línea ({modem['state']}); no se puede reiniciar remotamente.")
            modem["last_reboot_minutes_ago"] = 0
            modem["uptime"] = "0 minutos"
        return ActionResult(ok=True, detail="Reinicio remoto enviado al módem (CPE).", reference=f"RBT-{uuid4().hex[:6].upper()}")

    def create_ticket(self, client_id: int, category: str, description: str, priority: str) -> ActionResult:
        self._guard("create_ticket")
        step_key = TICKET_CATEGORIES.get(category)
        if step_key is None:
            raise BackendError(f"categoría de ticket desconocida: {category}")
        self._client_row(client_id)
        ticket_id = f"TCK-{uuid4().hex[:5].upper()}"
        with self._lock:
            self._data["tickets"].append({
                "ticket_id": ticket_id,
                "client_id": client_id,
                "category": step_key,
                "status": "abierto",
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "description": f"[{priority}] {description}",
            })
        return ActionResult(ok=True, detail=f"Ticket {step_key} creado con prioridad {priority}.", reference=ticket_id)

    def snapshot(self) -> dict:
        """Copy of the current mock state (for tests and debugging)."""
        return copy.deepcopy(self._data)
