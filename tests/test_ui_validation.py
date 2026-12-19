"""UI validation: required fields, normalization, and alignment with the API contract."""
from __future__ import annotations

import json

import pytest

from soporte_agent.agent import HumanDecision
from soporte_agent.api import StartRequest
from ui.validation import validate_decision, validate_start


@pytest.mark.parametrize("message, field", [("", "message"), ("   ", "message"), ("ok", "message"), ("x" * 1001, "message")])
def test_message_is_required_and_bounded(message, field):
    result = validate_start(message, "1010101010", "")
    assert not result.ok and field in result.errors and result.payload is None


@pytest.mark.parametrize("document, expected", [("10.101.010-10", "1010101010"), (" 1010101010 ", "1010101010"),
                                               ("AB12345", "AB12345"), ("", None)])
def test_document_is_optional_and_normalized(document, expected):
    result = validate_start("No tengo internet", document, "")
    assert result.ok and result.payload["document_id"] == expected


@pytest.mark.parametrize("document", ["123", "1010#1010", "x" * 21])
def test_invalid_document(document):
    assert "document_id" in validate_start("No tengo internet", document, "").errors


def test_phone_is_optional_and_validated():
    assert validate_start("Sin internet", "", "+57 300-123 4567").payload["contact_phone"] == "+573001234567"
    assert "contact_phone" in validate_start("Sin internet", "", "12ab").errors


def test_several_errors_are_reported_together():
    errors = validate_start("", "12", "abc").errors
    assert set(errors) == {"message", "document_id", "contact_phone"}


ARGS = {"client_id": 504, "categoria": "sin_potencia_losi", "descripcion": "Módem en LOS sin señal", "prioridad": "alta"}


def test_reviewer_is_required():
    assert "reviewer" in validate_decision("approve", " ", "", None, ARGS).errors
    assert validate_decision("approve", "op", "", None, ARGS).ok


@pytest.mark.parametrize("decision", ["reject", "edit"])
def test_reject_and_edit_require_a_comment(decision):
    edited = json.dumps({**ARGS, "prioridad": "media"})
    assert "comment" in validate_decision(decision, "operador", "", edited, ARGS).errors
    assert validate_decision(decision, "operador", "Motivo", edited, ARGS).ok


@pytest.mark.parametrize("edited, fragment", [("{no es json", "JSON válido"), ("[]", "objeto JSON"),
                                              (json.dumps(ARGS), "No cambiaste")])
def test_edited_arguments_must_be_a_changed_json_object(edited, fragment):
    errors = validate_decision("edit", "operador", "Motivo", edited, ARGS).errors
    assert fragment in errors["args"]


def test_edit_sends_only_the_changed_arguments():
    result = validate_decision("edit", "operador", "Teletrabajo", json.dumps({**ARGS, "prioridad": "media"}), ARGS)
    assert result.payload["args"] == {"prioridad": "media"}


def test_what_the_ui_accepts_the_api_accepts_too():
    start = validate_start("No tengo internet", "10.101.010-10", "+57 300 123 4567")
    StartRequest.model_validate(start.payload)
    decision = validate_decision("reject", "operador.demo", "Cliente pidió esperar", None, ARGS)
    HumanDecision.model_validate({"action_id": "act-1", **decision.payload})
