"""Form validation in the UI, before calling the API. Rules match the API contract
(StartRequest and HumanDecision); `tests/test_ui_validation.py` checks they stay aligned."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

DOCUMENT_RE = re.compile(r"^[A-Za-z0-9]{5,20}$")
PHONE_RE = re.compile(r"^\+?\d{7,15}$")
MESSAGE_MIN, MESSAGE_MAX = 3, 1000
REVIEWER_MIN, REVIEWER_MAX = 2, 80
COMMENT_MAX = 500


@dataclass
class FormResult:
    payload: dict[str, Any] | None = None
    errors: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def normalize_document(value: str) -> str:
    """'10.101.010-10' → '1010101010'. Keeps letters for passports."""
    return re.sub(r"[\s.\-]", "", value or "")


def normalize_phone(value: str) -> str:
    return re.sub(r"[\s\-()]", "", value or "")


def validate_start(message: str, document_id: str, phone: str) -> FormResult:
    result = FormResult()
    text = (message or "").strip()
    if not text:
        result.errors["message"] = "Contanos qué le pasa a tu servicio: este campo es obligatorio."
    elif len(text) < MESSAGE_MIN:
        result.errors["message"] = f"El mensaje es muy corto: escribí al menos {MESSAGE_MIN} caracteres."
    elif len(text) > MESSAGE_MAX:
        result.errors["message"] = f"El mensaje es muy largo: máximo {MESSAGE_MAX} caracteres."

    document = normalize_document(document_id)
    if document and not DOCUMENT_RE.match(document):
        result.errors["document_id"] = "El documento debe tener entre 5 y 20 letras o números, sin otros símbolos."

    phone_digits = normalize_phone(phone)
    if phone_digits and not PHONE_RE.match(phone_digits):
        result.errors["contact_phone"] = "El teléfono debe tener entre 7 y 15 dígitos (puede empezar con +)."

    if result.ok:
        result.payload = {"message": text, "document_id": document or None, "contact_phone": phone_digits or None}
    return result


def validate_decision(decision: str, reviewer: str, comment: str, edited_args: str | None,
                      original_args: dict[str, Any]) -> FormResult:
    """decision: approve | edit | reject. Reject and edit need a reason for the audit log."""
    result = FormResult()
    name = (reviewer or "").strip()
    if not name:
        result.errors["reviewer"] = "Indicá quién toma la decisión: el campo Operador es obligatorio."
    elif not REVIEWER_MIN <= len(name) <= REVIEWER_MAX:
        result.errors["reviewer"] = f"El nombre del operador debe tener entre {REVIEWER_MIN} y {REVIEWER_MAX} caracteres."

    note = (comment or "").strip()
    if decision in ("reject", "edit") and not note:
        action = "rechazar" if decision == "reject" else "aprobar con cambios"
        result.errors["comment"] = f"Para {action} el comentario es obligatorio: queda en la auditoría."
    elif len(note) > COMMENT_MAX:
        result.errors["comment"] = f"El comentario admite hasta {COMMENT_MAX} caracteres."

    args = None
    if decision == "edit":
        try:
            args = json.loads(edited_args or "")
        except json.JSONDecodeError as exc:
            result.errors["args"] = f"Los argumentos no son un JSON válido (línea {exc.lineno}): {exc.msg}."
        else:
            if not isinstance(args, dict) or not args:
                result.errors["args"] = "Los argumentos deben ser un objeto JSON con al menos un campo."
            elif args == original_args:
                result.errors["args"] = "No cambiaste ningún argumento: usá Aprobar."

    if result.ok:
        result.payload = {"decision": decision, "reviewer": name, "comment": note or None}
        if decision == "edit":
            result.payload["args"] = {k: v for k, v in args.items() if original_args.get(k) != v}
    return result
