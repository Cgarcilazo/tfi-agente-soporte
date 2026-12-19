"""HTTP contract: start, list pending, decide, errors 404 / 409 / 422."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from soporte_agent.api import app, get_service


@pytest.fixture
def client(service):
    app.dependency_overrides[get_service] = lambda: service
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_full_flow_over_http(client):
    assert client.get("/health").json()["planner"] == "scripted"
    created = client.post("/conversations", json={"message": "No tengo internet", "document_id": "1010101010"})
    assert created.status_code == 201
    view = created.json()
    assert view["status"] == "waiting_approval"

    pending = client.get("/conversations", params={"status": "waiting_approval"}).json()
    assert [p["thread_id"] for p in pending] == [view["thread_id"]]

    action = view["pending_action"]
    done = client.post(f"/conversations/{view['thread_id']}/decision",
                       json={"action_id": action["action_id"], "decision": "approve", "reviewer": "op.api"})
    assert done.status_code == 200
    assert done.json()["resolution"] == "reinicio_modem"
    again = client.post(f"/conversations/{view['thread_id']}/decision",
                        json={"action_id": action["action_id"], "decision": "approve", "reviewer": "op.api"})
    assert again.status_code == 409


def test_errors(client):
    assert client.get("/conversations/conv-inexistente").status_code == 404
    assert client.post("/conversations", json={"message": "x"}).status_code == 422
    assert client.post("/conversations", json={"message": "Sin internet", "document_id": "1.2"}).status_code == 422


def test_approvals_queue_filters_and_orders_by_priority(client):
    # One restart (media), one LOSI ticket (alta), one degraded-signal ticket (media).
    for doc in ("1010101010", "1040404040", "1050505050"):
        assert client.post("/conversations", json={"message": "No tengo internet", "document_id": doc}).json()["status"] == "waiting_approval"

    queue = client.get("/approvals").json()
    assert queue["total"] == 3
    assert queue["counts"]["por_tipo"] == {"reiniciar_modem": 1, "crear_ticket": 2}
    assert queue["counts"]["por_prioridad"] == {"media": 2, "alta": 1}
    assert queue["items"][0]["prioridad"] == "alta"  # high priority first

    tickets = client.get("/approvals", params={"tool": "crear_ticket"}).json()["items"]
    assert {i["categoria"] for i in tickets} == {"sin_potencia_losi", "senal_degradada"}
    both = client.get("/approvals", params=[("tool", "crear_ticket"), ("tool", "reiniciar_modem")]).json()
    assert len(both["items"]) == 3
    high = client.get("/approvals", params={"prioridad": "alta"}).json()["items"]
    assert [i["document_id"] for i in high] == ["1040404040"]
    by_category = client.get("/approvals", params={"categoria": "senal_degradada"}).json()["items"]
    assert [i["document_id"] for i in by_category] == ["1050505050"]
    assert [i["tool"] for i in client.get("/approvals", params={"document_id": "1010"}).json()["items"]] == ["reiniciar_modem"]
    assert client.get("/approvals", params={"tool": "borrar_cliente"}).status_code == 422
