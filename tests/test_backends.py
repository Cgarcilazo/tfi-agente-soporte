"""MCP integration (real protocol, server in-process) and the sysbrazo HTTP adapter (mocked transport)."""
from __future__ import annotations

import json

import httpx
import pytest

from soporte_agent.backends.mcp_backend import McpBackend
from soporte_agent.backends.sysbrazo import SysbrazoBackend
from soporte_agent.domain import BackendError, NotSupportedError


def test_mcp_backend_roundtrip_with_in_process_server():
    from soporte_agent.mock_server import server

    backend = McpBackend(server.mcp)
    client = backend.get_client("1010101010")
    assert client and client.client_id == 501
    assert backend.get_client("5555555") is None
    assert backend.check_outage(502).affected is True
    assert backend.get_modem_status(505).rx_power.status == "critical"
    assert backend.get_open_tickets(507)[0].ticket_id == "TCK-9001"
    assert backend.create_ticket(504, "sin_potencia_losi", "Módem en LOS sin señal", "alta").ok


def test_mcp_backend_unreachable_server_raises_backend_error():
    with pytest.raises(BackendError):
        McpBackend("http://127.0.0.1:9/mcp", timeout_seconds=2).get_client("1010101010")


def sysbrazo_transport(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path == "/api/botmaker/client/by-document":
            if request.url.params["document_id"] == "404404":
                return httpx.Response(404, json={"data": {"error": "Client not found"}})
            return httpx.Response(200, json={"data": [{"id": 77, "full_name": "Cliente Prueba", "city": "Bogotá",
                                                       "internet_status": "Suspendido", "suspended_days": 2,
                                                       "internet_plan": "Fibra 300", "balance": {"days": 0}}]})
        if path == "/api/botmaker/client/check-incidents":
            return httpx.Response(200, json={"affected": True, "incident_type": "krill",
                                             "incident_message": "Estamos trabajando en la restauración del servicio."})
        if path == "/interno/onu/77":
            return httpx.Response(200, json={"state": "LOS", "rxPower": {"value": None, "status": "critical"}, "uptime": None})
        if path == "/api/botmaker/client/77/tickets":
            return httpx.Response(200, json={"data": [{"id": 1, "status": "Abierto", "name": "Sin potencia"},
                                                      {"id": 2, "status": "Cerrado", "name": "Viejo"}]})
        if path == "/api/portal/technical_support/reboot-cpe/77":
            return httpx.Response(200, json={"success": True})
        if path == "/api/botmaker/technical_support/create-ticket":
            return httpx.Response(200, json={"success": True, "ticket_id": 991})
        return httpx.Response(500)

    return httpx.MockTransport(handler)


def make_adapter(requests, **kwargs) -> SysbrazoBackend:
    kwargs.setdefault("onu_status_path", "/interno/onu/{client_id}")
    return SysbrazoBackend("http://sysbrazo.test", "fibrazochat", "secreto", transport=sysbrazo_transport(requests), **kwargs)


def test_sysbrazo_adapter_maps_bot_endpoints():
    requests: list[httpx.Request] = []
    adapter = make_adapter(requests)
    client = adapter.get_client("123456")
    assert client.client_id == 77 and client.suspended and client.balance_days == 0
    assert requests[0].headers["Authorization"].startswith("Basic ")
    assert adapter.get_client("404404") is None
    outage = adapter.check_outage(77, contact_phone="3001234567")
    assert outage.affected and requests[-1].url.params["phone_number"] == "3001234567"
    assert adapter.get_modem_status(77).state == "los"
    assert [t.ticket_id for t in adapter.get_open_tickets(77)] == ["1"]


def test_sysbrazo_writes_are_dry_run_by_default():
    requests: list[httpx.Request] = []
    adapter = make_adapter(requests)
    adapter.get_client("123456")
    result = adapter.create_ticket(77, "sin_potencia_losi", "Módem en LOS", "alta")
    assert result.dry_run and "TICKET_NO_DAMAGE_VISIBLE_LOSI" in result.detail
    assert not any(r.method == "POST" for r in requests)


def test_sysbrazo_create_ticket_sends_autodiagnostic_step_key():
    requests: list[httpx.Request] = []
    adapter = make_adapter(requests, allow_writes=True)
    result = adapter.create_ticket(77, "senal_degradada", "Potencia rx crítica", "media")
    assert result.ok and result.reference == "991"
    body = json.loads(requests[-1].content)
    assert body["clientId"] == 77 and body["step"]["ticket_data"] == "TICKET_NO_DAMAGE_VISIBLE"


def test_sysbrazo_restart_needs_portal_session():
    with pytest.raises(NotSupportedError):
        make_adapter([]).restart_modem(77, "sin navegación")


def test_sysbrazo_outage_needs_phone_and_server_errors_are_backend_errors():
    requests: list[httpx.Request] = []
    adapter = make_adapter(requests)
    adapter.get_client("123456")
    with pytest.raises(NotSupportedError):
        adapter.check_outage(77)
    with pytest.raises(BackendError):
        adapter.get_open_tickets(12345)  # the fake transport answers 500


def test_sysbrazo_restart_sends_the_portal_bearer_token():
    requests: list[httpx.Request] = []
    adapter = make_adapter(requests, portal_token="jwt-de-prueba", allow_writes=True)
    adapter.restart_modem(77, "sin navegación")
    assert requests[-1].headers["Authorization"] == "Bearer jwt-de-prueba"


def test_sysbrazo_modem_status_needs_the_configured_route():
    with pytest.raises(NotSupportedError):
        make_adapter([], onu_status_path=None).get_modem_status(77)
