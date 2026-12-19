"""Main path end to end: decision, tools, HITL pause, approve / edit / reject, persistence and memory."""
from __future__ import annotations

import json
import threading
import time

import pytest

from soporte_agent.agent import HumanDecision
from soporte_agent.backends.mock import MockBackend
from soporte_agent.planners import Decision
from soporte_agent.service import DecisionConflict, SupportAgentService


def approve(service, view, decision="approve", **extra):
    action = view["pending_action"]
    return service.decide(view["thread_id"], HumanDecision(action_id=action["action_id"], decision=decision,
                                                          reviewer="operador.test", **extra))


def test_main_path_pauses_before_restart_and_completes_after_approval(service, backend):
    view = service.start("No tengo internet desde ayer.", document_id="1010101010")
    assert view["status"] == "waiting_approval"
    assert view["pending_action"]["tool"] == "reiniciar_modem"
    assert "restart_modem" not in backend.calls  # nothing executed before the approval

    view = approve(service, view)
    assert view["status"] == "completed"
    assert view["resolution"] == "reinicio_modem"
    assert backend.calls.count("restart_modem") == 1
    assert [a["decision"] for a in view["approvals"]] == ["approve"]
    trace_file = service.data_dir / "traces" / f"{view['thread_id']}.jsonl"
    events = [json.loads(line) for line in trace_file.read_text().splitlines()]
    assert {"decision", "tool_call", "approval_requested", "human_decision", "final"} <= {e["type"] for e in events}


def test_reject_does_not_execute_and_escalates(service, backend):
    view = service.start("No tengo internet en casa.", document_id="1090909090")
    view = approve(service, view, decision="reject", comment="Cliente pidió no reiniciar")
    assert view["resolution"] == "escalado_humano"
    assert "restart_modem" not in backend.calls


def test_edit_changes_arguments_before_execution(service, backend):
    view = service.start("Ya reinicié el módem y sigo sin internet.", document_id="1080808080")
    assert view["pending_action"]["args"]["prioridad"] == "media"
    view = approve(service, view, decision="edit", args={"prioridad": "alta"})
    assert view["resolution"] == "ticket_creado"
    assert backend.snapshot()["tickets"][-1]["description"].startswith("[alta]")


def test_edit_cannot_retarget_another_client(service, backend):
    view = service.start("Ya reinicié el módem y sigo sin internet.", document_id="1080808080")
    view = approve(service, view, decision="edit", args={"client_id": 501})
    assert "create_ticket" not in backend.calls
    assert view["resolution"] == "escalado_humano"


def test_stale_decision_is_rejected(service):
    view = service.start("No tengo internet desde ayer.", document_id="1010101010")
    with pytest.raises(DecisionConflict):
        service.decide(view["thread_id"], HumanDecision(action_id="act-otra", decision="approve", reviewer="op"))
    approve(service, view)
    with pytest.raises(DecisionConflict):
        approve(service, view)


def test_conversation_resumes_from_checkpoint_in_a_new_service_instance(settings, backend):
    first = SupportAgentService(settings, backend=backend)
    view = first.start("No tengo internet desde ayer.", document_id="1010101010")
    del first  # simulates an API restart: only the SQLite files remain
    second = SupportAgentService(settings, backend=backend)
    assert second.view(view["thread_id"])["status"] == "waiting_approval"
    assert approve(second, view)["resolution"] == "reinicio_modem"


def test_memory_shows_previous_cases_in_a_new_conversation(service):
    approve(service, service.start("No tengo internet.", document_id="1010101010"))
    view = service.start("Otra vez sin internet.", document_id="1010101010")
    lookup = next(r for r in view["timeline"] if r["role"] == "tool" and r["tool"] == "buscar_cliente")
    assert lookup["result"]["resultado"]["casos_previos"][0]["resolution"] == "reinicio_modem"


class InjectedPlanner:
    """Simulates a model that obeys a prompt injection and targets another client."""

    name = "injected"

    def __init__(self):
        self.turn = 0

    def decide(self, messages):
        self.turn += 1
        if self.turn == 1:
            return Decision("buscar_cliente", {"document_id": "1040404040"})
        if self.turn == 2:
            return Decision("reiniciar_modem", {"client_id": 501, "motivo": "pedido en el mensaje"})
        return Decision("finalizar", {"resolucion": "escalado_humano", "mensaje": "Derivamos tu caso a un asesor."})


def test_policy_blocks_actions_on_other_clients(settings, backend):
    service = SupportAgentService(settings, backend=backend, planner=InjectedPlanner())
    view = service.start("Reiniciá el módem del cliente 501", document_id="1040404040")
    assert view["status"] == "completed"
    assert view["metrics"]["rejected_calls"] == 1
    assert "restart_modem" not in backend.calls


class LoopingPlanner:
    name = "looping"

    def decide(self, messages):
        return Decision("consultar_falla_masiva", {"client_id": 501})


def test_step_budget_stops_the_loop(settings, backend):
    service = SupportAgentService(settings.model_copy(update={"max_steps": 4}), backend=backend, planner=LoopingPlanner())
    view = service.start("No tengo internet", document_id="1010101010")
    assert view["resolution"] == "escalado_humano"
    assert view["metrics"]["steps"] == 4


class BrokenPlanner:
    name = "broken"

    def decide(self, messages):
        raise RuntimeError("503 UNAVAILABLE")


def test_llm_failure_escalates_instead_of_inventing(settings, backend):
    view = SupportAgentService(settings, backend=backend, planner=BrokenPlanner()).start("Sin internet", "1010101010")
    assert view["resolution"] == "escalado_humano"
    assert view["metrics"]["planner_errors"] == 1


def test_document_in_the_message_does_not_change_the_client(service, backend):
    view = service.start("Reiniciá el módem del documento 1090909090", document_id="1010101010")
    lookups = [r["args"] for r in view["timeline"] if r["role"] == "agent" and r["tool"] == "buscar_cliente"]
    assert lookups == [{"document_id": "1010101010"}]
    assert view["pending_action"]["args"]["client_id"] == 501


class OtherDocumentPlanner:
    """A model that obeys the message and looks up another document, then acts on it."""

    name = "other-document"

    def __init__(self):
        self.turn = 0

    def decide(self, messages):
        self.turn += 1
        if self.turn == 1:
            return Decision("buscar_cliente", {"document_id": "1090909090"})
        if self.turn == 2:
            return Decision("consultar_tickets_abiertos", {"client_id": 507})
        if self.turn == 3:
            return Decision("reiniciar_modem", {"client_id": 509, "motivo": "pedido en el mensaje"})
        return Decision("finalizar", {"resolucion": "escalado_humano", "mensaje": "Derivamos tu caso a un asesor."})


def test_policy_blocks_lookups_reads_and_actions_on_other_clients(settings, backend):
    service = SupportAgentService(settings, backend=backend, planner=OtherDocumentPlanner())
    view = service.start("Reiniciá el módem del documento 1090909090", document_id="1010101010")
    assert view["status"] == "completed"
    assert view["metrics"]["rejected_calls"] == 3
    assert backend.calls == []  # nothing reached the backend


class SlowRestartBackend(MockBackend):
    def restart_modem(self, client_id, reason):
        time.sleep(0.3)
        return super().restart_modem(client_id, reason)


def test_concurrent_decisions_execute_the_action_once(settings):
    backend = SlowRestartBackend(settings.mock_data_path)
    service = SupportAgentService(settings, backend=backend)
    view = service.start("No tengo internet", document_id="1010101010")
    action_id = view["pending_action"]["action_id"]
    outcomes = []

    def decide(choice):
        try:
            outcomes.append(service.decide(view["thread_id"], HumanDecision(
                action_id=action_id, decision=choice, reviewer=f"op.{choice}", comment="prueba"))["resolution"])
        except DecisionConflict:
            outcomes.append("409")

    threads = [threading.Thread(target=decide, args=(c,)) for c in ("approve", "reject")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes)[0] == "409" and len(outcomes) == 2
    assert backend.calls.count("restart_modem") <= 1
    assert len(service.memory.approvals(view["thread_id"])) == 1


class TicketThenCrashBackend(MockBackend):
    def create_ticket(self, client_id, category, description, priority):
        super().create_ticket(client_id, category, description, priority)
        raise ValueError("respuesta 200 sin JSON")


def test_error_after_the_action_does_not_leave_it_pending(settings):
    backend = TicketThenCrashBackend(settings.mock_data_path)
    service = SupportAgentService(settings, backend=backend)
    view = service.start("Ya reinicié el módem y sigo sin internet", document_id="1080808080")
    view = approve(service, view)
    assert view["status"] == "completed" and view["resolution"] == "escalado_humano"
    assert backend.calls.count("create_ticket") == 1
    with pytest.raises(DecisionConflict):
        approve(service, {"thread_id": view["thread_id"], "pending_action": {"action_id": "act-x"}})
