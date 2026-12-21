"""Intent gate: out-of-scope messages end before any tool touches the client's account."""
from __future__ import annotations

import pytest

from soporte_agent.intent import IntentOutcome, IntentResult, KeywordIntentClassifier
from soporte_agent.service import SupportAgentService


@pytest.mark.parametrize("text, expected", [
    ("otra cosa", "fuera_de_alcance"),
    ("Hola, buenas tardes", "fuera_de_alcance"),
    ("Quiero contratar Netflix", "fuera_de_alcance"),
    ("asdf qwer", "fuera_de_alcance"),
    ("No tengo internet desde ayer", "sin_servicio"),
    ("El módem tiene una luz roja y no hay internet", "sin_servicio"),
    ("Internet anda lento a la noche", "sin_servicio"),
    ("¿Cómo cambio la clave del WiFi?", "consulta_soporte"),
    ("¿Qué significan las luces del módem?", "consulta_soporte"),
    # Examples from the README "Qué atiende el agente" table.
    ("Se corta a cada rato", "sin_servicio"),
    ("El módem tiene una luz roja", "sin_servicio"),
    ("Ya reinicié y sigo sin internet", "sin_servicio"),
    ("¿Cómo reinicio el módem a mano?", "consulta_soporte"),
    ("¿Cómo recargo el servicio?", "consulta_soporte"),
    # Whole-word matching: "apagar" is not "pagar", "hermano" is not "a mano".
    ("Hay que apagar el router a cada rato", "sin_servicio"),
    ("Recargué y sigo sin poder navegar", "sin_servicio"),
    ("Mi hermano dice que no anda internet", "sin_servicio"),
    ("No me carga ninguna página", "sin_servicio"),
    ("No puedo entrar a ninguna página web", "sin_servicio"),
])
def test_keyword_classifier(text, expected):
    assert KeywordIntentClassifier().classify(text).accepted == expected


def test_out_of_scope_message_does_not_start_the_diagnosis(service, backend):
    view = service.start("otra cosa", document_id="1010101010")
    assert view["status"] == "completed"
    assert view["intent"] == "fuera_de_alcance"
    assert view["resolution"] == "fuera_de_alcance"
    assert backend.calls == []  # no tool touched the client's account
    assert view["metrics"]["steps"] == 0


class FixedClassifier:
    name = "fixed"

    def __init__(self, intent, confidence):
        self.result = IntentResult(intent=intent, confidence=confidence, motivo="prueba")

    def classify(self, text):
        from soporte_agent.intent import _accept

        return IntentOutcome(self.result, _accept(self.result), latency_ms=0.0)


def test_low_confidence_asks_instead_of_diagnosing(settings, backend):
    service = SupportAgentService(settings, backend=backend, intent_classifier=FixedClassifier("sin_servicio", 0.4))
    view = service.start("no sé, algo raro", document_id="1010101010")
    assert view["resolution"] == "fuera_de_alcance"
    assert backend.calls == []


class BrokenClassifier:
    name = "broken"

    def classify(self, text):
        raise RuntimeError("503 UNAVAILABLE")


def test_classifier_failure_falls_back_to_the_agent(settings, backend):
    service = SupportAgentService(settings, backend=backend, intent_classifier=BrokenClassifier())
    view = service.start("No tengo internet", document_id="1010101010")
    assert view["status"] == "waiting_approval"
    assert any(e["type"] == "intent_error" for e in view["trace"])


@pytest.mark.parametrize("text, resolution", [
    ("¿Cómo reinicio el módem a mano?", "consulta_resuelta"),
    ("¿Cómo recargo el servicio?", "consulta_resuelta"),
    ("Internet anda muy lento", None),          # diagnosis: proposes an action, no resolution yet
    ("El módem tiene una luz roja", None),
])
def test_reference_policy_follows_the_intent(service, text, resolution):
    view = service.start(text, document_id="1010101010")
    assert view["resolution"] == resolution


@pytest.mark.parametrize("question, section", [
    ("¿Cómo cambio la clave del WiFi?", "Cambiar la clave del WiFi"),
    ("¿Qué significan las luces del módem?", "Luces del módem"),
    ("¿Cómo reinicio el módem a mano?", "Reiniciar el módem manualmente"),
    ("¿Cómo recargo el servicio?", "Recargar o pagar el servicio"),
])
def test_readme_questions_get_the_right_answer(service, question, section):
    view = service.start(question)
    assert view["resolution"] == "consulta_resuelta"
    kb = next(r for r in view["timeline"] if r["role"] == "tool" and r["tool"] == "buscar_base_conocimiento")
    assert kb["result"]["resultado"]["resultados"][0]["seccion"] == section
