"""MCP server that imitates the sysbrazo support API over synthetic data.

Run it with:
    python -m soporte_agent.mock_server.server
It listens on http://127.0.0.1:8765/mcp (MCP_HOST / MCP_PORT to change it).
"""
from __future__ import annotations

import os
from typing import Any

from mcp.server import MCPServer

from soporte_agent.backends.mock import MockBackend
from soporte_agent.config import get_settings

mcp = MCPServer(
    "sysbrazo-mock",
    instructions="Imitación de la API de soporte de sysbrazo con datos sintéticos. Las escrituras quedan en memoria.",
)
_backend = MockBackend(get_settings().mock_data_path)


@mcp.tool()
def get_client(document_id: str) -> dict[str, Any]:
    """Busca un cliente por número de documento. Devuelve found=false si no existe."""
    profile = _backend.get_client(document_id)
    return {"found": profile is not None, "client": profile.model_dump() if profile else None}


@mcp.tool()
def check_outage(client_id: int, contact_phone: str | None = None) -> dict[str, Any]:
    """Indica si el cliente está afectado por una falla masiva abierta."""
    return _backend.check_outage(client_id, contact_phone).model_dump()


@mcp.tool()
def get_modem_status(client_id: int) -> dict[str, Any]:
    """Estado del módem (ONU) según Krill: estado, potencia óptica y último reinicio."""
    return _backend.get_modem_status(client_id).model_dump()


@mcp.tool()
def get_open_tickets(client_id: int) -> dict[str, Any]:
    """Tickets de soporte abiertos del cliente."""
    return {"tickets": [t.model_dump() for t in _backend.get_open_tickets(client_id)]}


@mcp.tool()
def restart_modem(client_id: int, reason: str) -> dict[str, Any]:
    """Envía un reinicio remoto al módem del cliente."""
    return _backend.restart_modem(client_id, reason).model_dump()


@mcp.tool()
def create_ticket(client_id: int, category: str, description: str, priority: str) -> dict[str, Any]:
    """Crea un ticket de soporte técnico con una categoría de autodiagnóstico."""
    return _backend.create_ticket(client_id, category, description, priority).model_dump()


def main() -> None:
    mcp.run(
        transport="streamable-http",
        stateless_http=True,
        json_response=True,
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8765")),
    )


if __name__ == "__main__":
    main()
