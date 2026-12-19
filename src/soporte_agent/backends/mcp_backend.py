"""SupportBackend that talks to an MCP server (the sysbrazo mock or any compatible server)."""
from __future__ import annotations

import asyncio
from typing import Any

from pydantic import ValidationError

from soporte_agent.domain import (
    ActionResult,
    BackendError,
    ClientProfile,
    ModemStatus,
    OutageStatus,
    Ticket,
)


class McpBackend:
    """Each call opens a short MCP session. `target` is a URL or an in-process server object."""

    name = "mcp"

    def __init__(self, target: Any, timeout_seconds: float = 10.0):
        self.target = target
        self.timeout_seconds = timeout_seconds

    async def _call_async(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        from mcp import Client

        async with Client(self.target) as client:
            result = await asyncio.wait_for(client.call_tool(tool, args), self.timeout_seconds)
        if result.is_error:
            text = " ".join(getattr(part, "text", "") for part in result.content)
            raise BackendError(f"MCP {tool} devolvió error: {text[:200]}")
        data = result.structured_content or {}
        # Non-object returns arrive wrapped as {"result": ...}.
        return data.get("result", data) if set(data) == {"result"} else data

    def _call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            return asyncio.run(self._call_async(tool, args))
        except BackendError:
            raise
        except Exception as exc:  # connection refused, timeout, protocol error
            raise BackendError(f"No se pudo consultar el servidor MCP ({type(exc).__name__}: {exc})") from exc

    @staticmethod
    def _parse(model, data):
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise BackendError(f"Respuesta del servidor MCP con un formato inesperado: {exc.error_count()} errores") from exc

    def get_client(self, document_id: str) -> ClientProfile | None:
        data = self._call("get_client", {"document_id": document_id})
        return self._parse(ClientProfile, data.get("client")) if data.get("found") else None

    def check_outage(self, client_id: int, contact_phone: str | None = None) -> OutageStatus:
        return self._parse(OutageStatus, self._call("check_outage", {"client_id": client_id, "contact_phone": contact_phone}))

    def get_modem_status(self, client_id: int) -> ModemStatus:
        return self._parse(ModemStatus, self._call("get_modem_status", {"client_id": client_id}))

    def get_open_tickets(self, client_id: int) -> list[Ticket]:
        data = self._call("get_open_tickets", {"client_id": client_id})
        return [self._parse(Ticket, t) for t in data.get("tickets", [])]

    def restart_modem(self, client_id: int, reason: str) -> ActionResult:
        return self._parse(ActionResult, self._call("restart_modem", {"client_id": client_id, "reason": reason}))

    def create_ticket(self, client_id: int, category: str, description: str, priority: str) -> ActionResult:
        return self._parse(ActionResult, self._call(
            "create_ticket",
            {"client_id": client_id, "category": category, "description": description, "priority": priority},
        ))
