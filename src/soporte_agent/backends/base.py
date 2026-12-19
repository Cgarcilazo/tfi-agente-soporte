"""Backend contract: the operations the support tools need from sysbrazo."""
from __future__ import annotations

from typing import Protocol

from soporte_agent.domain import ActionResult, ClientProfile, ModemStatus, OutageStatus, Ticket


class SupportBackend(Protocol):
    """Implemented by the in-process mock, the MCP client and the sysbrazo HTTP adapter.

    `get_client` returns None when the document does not exist. Any failure to
    reach the source raises `BackendError`, so the agent can tell
    "not found" apart from "could not search".
    """

    name: str

    def get_client(self, document_id: str) -> ClientProfile | None: ...

    def check_outage(self, client_id: int, contact_phone: str | None = None) -> OutageStatus: ...

    def get_modem_status(self, client_id: int) -> ModemStatus: ...

    def get_open_tickets(self, client_id: int) -> list[Ticket]: ...

    def restart_modem(self, client_id: int, reason: str) -> ActionResult: ...

    def create_ticket(
        self, client_id: int, category: str, description: str, priority: str
    ) -> ActionResult: ...
