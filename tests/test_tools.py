"""Tools: schema validation, policy, error handling and each handler against the mock."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from soporte_agent import tools
from soporte_agent.backends.mock import MockBackend
from soporte_agent.memory import CaseMemory
from soporte_agent.skills import load_skill
from soporte_agent.tools import ToolContext, ToolPolicyError


@pytest.fixture
def skill(settings):
    return load_skill(settings.skill_dir)


@pytest.fixture
def ctx(settings, backend, skill, tmp_path):
    return ToolContext(backend=backend, skill=skill, memory=CaseMemory(tmp_path / "m.sqlite"), thread_id="t1")


def run(name, args, ctx, skill):
    return tools.execute(name, tools.validate_call(name, args, skill), ctx)


def test_skill_declares_only_registered_tools(skill):
    assert {t.name for t in tools.tools_for_skill(skill)} == set(skill.allowed_tools)
    assert {name for name, spec in tools.TOOLS.items() if spec.side_effect} == {"reiniciar_modem", "crear_ticket"}


def test_buscar_cliente_found_and_not_found(ctx, skill):
    found = run("buscar_cliente", {"document_id": "1010101010"}, ctx, skill)
    assert found["ok"] and found["resultado"]["found"]
    assert found["resultado"]["cliente"]["client_id"] == 501
    missing = run("buscar_cliente", {"document_id": "5555555"}, ctx, skill)
    assert missing["ok"] and missing["resultado"] == {"found": False, "document_id": "5555555"}


@pytest.mark.parametrize("args", [{"document_id": "12"}, {"document_id": "10.101.010"}, {}])
def test_buscar_cliente_rejects_invalid_document(args, skill):
    with pytest.raises(ValidationError):
        tools.validate_call("buscar_cliente", args, skill)


def test_unknown_tool_is_rejected(skill):
    with pytest.raises(ToolPolicyError):
        tools.validate_call("borrar_cliente", {}, skill)


def test_read_tools(ctx, skill):
    assert run("consultar_falla_masiva", {"client_id": 502}, ctx, skill)["resultado"]["affected"] is True
    assert run("consultar_falla_masiva", {"client_id": 501}, ctx, skill)["resultado"]["affected"] is False
    assert run("consultar_tickets_abiertos", {"client_id": 507}, ctx, skill)["resultado"]["cantidad"] == 1
    modem = run("consultar_estado_modem", {"client_id": 504}, ctx, skill)["resultado"]
    assert modem["state"] == "los"


def test_knowledge_base_search(ctx, skill):
    result = run("buscar_base_conocimiento", {"consulta": "¿Cómo cambio la clave del WiFi?"}, ctx, skill)
    assert result["resultado"]["resultados"][0]["seccion"] == "Cambiar la clave del WiFi"


def test_crear_ticket_validates_category_and_priority(skill):
    with pytest.raises(ValidationError):
        tools.validate_call("crear_ticket", {"client_id": 1, "categoria": "otra", "descripcion": "descripcion larga", "prioridad": "alta"}, skill)
    with pytest.raises(ValidationError):
        tools.validate_call("crear_ticket", {"client_id": 1, "categoria": "sin_navegacion", "descripcion": "corta", "prioridad": "urgente"}, skill)


def test_side_effects_only_on_identified_client(skill):
    args = tools.validate_call("reiniciar_modem", {"client_id": 501, "motivo": "sin navegación"}, skill)
    tools.check_client_policy("reiniciar_modem", args, identified_client_id=501)
    with pytest.raises(ToolPolicyError):
        tools.check_client_policy("reiniciar_modem", args, identified_client_id=504)
    with pytest.raises(ToolPolicyError):
        tools.check_client_policy("reiniciar_modem", args, identified_client_id=None)


def test_reads_are_also_limited_to_the_identified_client(skill):
    args = tools.validate_call("consultar_tickets_abiertos", {"client_id": 507}, skill)
    with pytest.raises(ToolPolicyError):
        tools.check_client_policy("consultar_tickets_abiertos", args, identified_client_id=501)
    kb = tools.validate_call("buscar_base_conocimiento", {"consulta": "clave del wifi"}, skill)
    tools.check_client_policy("buscar_base_conocimiento", kb, identified_client_id=None)  # no client needed


def test_buscar_cliente_is_limited_to_the_conversation_document(skill):
    other = tools.validate_call("buscar_cliente", {"document_id": "1090909090"}, skill)
    with pytest.raises(ToolPolicyError):
        tools.check_client_policy("buscar_cliente", other, None, expected_document="1010101010")
    with pytest.raises(ToolPolicyError):
        tools.check_client_policy("buscar_cliente", other, 501, identified_document="1010101010")
    tools.check_client_policy("buscar_cliente", other, None)  # no form document and nobody identified yet


def test_backend_failure_is_an_observation_not_a_crash(settings, skill, tmp_path):
    failing = MockBackend(settings.mock_data_path, fail_operations={"get_modem_status"})
    ctx = ToolContext(backend=failing, skill=skill, memory=CaseMemory(tmp_path / "m.sqlite"), thread_id="t1")
    result = run("consultar_estado_modem", {"client_id": 501}, ctx, skill)
    assert result == {"ok": False, "error_type": "fuente_no_disponible", "error": "sysbrazo mock no responde (get_modem_status)"}


def test_restart_and_ticket_change_mock_state(ctx, skill, backend):
    restart = run("reiniciar_modem", {"client_id": 501, "motivo": "sin navegación"}, ctx, skill)["resultado"]
    assert restart["ok"] and restart["reference"].startswith("RBT-")
    assert backend.get_modem_status(501).last_reboot_minutes_ago == 0
    ticket = run("crear_ticket", {"client_id": 504, "categoria": "sin_potencia_losi", "descripcion": "Módem en LOS sin señal",
                                  "prioridad": "alta"}, ctx, skill)["resultado"]
    assert ticket["ok"]
    assert any(t.category == "TICKET_NO_DAMAGE_VISIBLE_LOSI" for t in backend.get_open_tickets(504))


def test_unexpected_errors_become_observations(ctx, skill, backend, monkeypatch):
    monkeypatch.setattr(backend, "get_modem_status", lambda client_id: (_ for _ in ()).throw(ValueError("payload raro")))
    result = run("consultar_estado_modem", {"client_id": 501}, ctx, skill)
    assert result == {"ok": False, "error_type": "error_interno", "error": "ValueError: payload raro"}
