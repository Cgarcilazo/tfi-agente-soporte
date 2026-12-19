"""Streamlit UI: the customer chat and the operator approval queue, both over the HTTP API.

Run: streamlit run ui/streamlit_app.py   (API_URL defaults to http://127.0.0.1:8010)
"""
from __future__ import annotations

import json
import os

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8010").rstrip("/")
RESOLUTION_LABELS = {
    "falla_masiva": "Falla masiva informada",
    "suspendido_pago": "Servicio suspendido por pago",
    "reinicio_modem": "Módem reiniciado",
    "ticket_creado": "Ticket técnico creado",
    "ticket_existente": "Ya tenía un ticket abierto",
    "verificar_energia": "Revisar energía del módem",
    "cliente_no_encontrado": "Cliente no encontrado",
    "consulta_resuelta": "Consulta resuelta",
    "datos_insuficientes": "Faltan datos",
    "escalado_humano": "Derivado a un asesor",
    "fuera_de_alcance": "Consulta fuera de alcance",
}

st.set_page_config(page_title="Agente de soporte · Sin internet", layout="wide")


def api(method: str, path: str, **kwargs):
    try:
        response = requests.request(method, f"{API_URL}{path}", timeout=180, **kwargs)
    except requests.RequestException as exc:
        st.error(f"La API no responde en {API_URL}: {exc}")
        st.stop()
    if response.status_code >= 400:
        st.error(f"{response.status_code}: {response.text}")
        return None
    return response.json()


def show_timeline(view: dict) -> None:
    for row in view["timeline"]:
        if row["role"] == "user":
            st.chat_message("user").write(row["text"])
        elif row["role"] == "agent":
            st.chat_message("assistant").markdown(f"**Decide:** `{row['tool']}` `{json.dumps(row['args'], ensure_ascii=False)}`")
        else:
            with st.chat_message("assistant", avatar="🔧").expander(f"Resultado de `{row['tool']}`"):
                st.json(row["result"])


def show_metrics(view: dict) -> None:
    m = view["metrics"]
    cols = st.columns(5)
    cols[0].metric("Pasos", m["steps"])
    cols[1].metric("Tools ejecutadas", len(m["tools_called"]))
    cols[2].metric("Errores de tools", m["tool_errors"])
    cols[3].metric("Latencia LLM (s)", round(m["llm_latency_ms"] / 1000, 1))
    cols[4].metric("Tokens (in/out)", f"{m['input_tokens']}/{m['output_tokens']}")


health = api("GET", "/health")
st.title("Agente de soporte «Sin internet»")
st.caption(f"Planner: **{health['planner']}** · Backend: **{health['backend']}** · Skill: **{health['skill']}**")

tab_client, tab_operator = st.tabs(["Cliente", "Operador · aprobaciones"])

with tab_client:
    with st.form("start"):
        message = st.text_area("Contanos qué pasa", "No tengo internet desde ayer a la noche.")
        document_id = st.text_input("Documento del titular", "1010101010")
        phone = st.text_input("Teléfono de contacto (opcional)", "")
        submitted = st.form_submit_button("Enviar")
    if submitted:
        body = {"message": message, "document_id": document_id or None, "contact_phone": phone or None}
        with st.spinner("El agente está revisando tu servicio..."):
            st.session_state["view"] = api("POST", "/conversations", json=body)

    view = st.session_state.get("view")
    if view:
        if view["thread_id"]:
            refreshed = api("GET", f"/conversations/{view['thread_id']}")
            view = refreshed or view
        st.caption(f"Conversación `{view['thread_id']}` · intención detectada: **{view.get('intent') or 'sin clasificar'}**")
        show_timeline(view)
        if view["status"] == "waiting_approval":
            action = view["pending_action"]
            st.info(f"El agente propuso **{action['tool']}**. Un operador tiene que aprobarlo (pestaña Operador).")
        elif view["resolution"] == "fuera_de_alcance":
            st.warning(view["final_message"])
        elif view["status"] == "completed":
            st.success(f"{RESOLUTION_LABELS.get(view['resolution'], view['resolution'])}: {view['final_message']}")
        show_metrics(view)

with tab_operator:
    reviewer = st.text_input("Operador", "operador.demo")
    if st.button("Actualizar"):
        st.rerun()
    pending = api("GET", "/conversations", params={"status": "waiting_approval"}) or []
    if not pending:
        st.write("No hay acciones pendientes de aprobación.")
    for conv in pending:
        detail = api("GET", f"/conversations/{conv['thread_id']}")
        if not detail or not detail["pending_action"]:
            continue
        action = detail["pending_action"]
        with st.container(border=True):
            st.subheader(f"{action['tool']} · documento {conv['document_id'] or '-'}")
            st.caption(f"{conv['thread_id']} · {action['action_id']} · propuesta {action['proposed_at']}")
            st.json(action["args"])
            with st.expander("Evidencia que juntó el agente"):
                show_timeline(detail)
            edited = st.text_area("Argumentos (para modificar)", json.dumps(action["args"], ensure_ascii=False, indent=2),
                                  key=f"args-{action['action_id']}")
            comment = st.text_input("Comentario", key=f"comment-{action['action_id']}")
            c1, c2, c3 = st.columns(3)
            decision = None
            if c1.button("Aprobar", key=f"ok-{action['action_id']}", type="primary"):
                decision = {"decision": "approve"}
            if c2.button("Aprobar con cambios", key=f"edit-{action['action_id']}"):
                try:
                    decision = {"decision": "edit", "args": json.loads(edited)}
                except json.JSONDecodeError as exc:
                    st.error(f"JSON inválido: {exc}")
            if c3.button("Rechazar", key=f"no-{action['action_id']}"):
                decision = {"decision": "reject"}
            if decision:
                payload = {"action_id": action["action_id"], "reviewer": reviewer, "comment": comment or None, **decision}
                with st.spinner("Ejecutando la decisión..."):
                    result = api("POST", f"/conversations/{conv['thread_id']}/decision", json=payload)
                if result:
                    st.success(f"Resultado: {RESOLUTION_LABELS.get(result['resolution'], result['resolution'])}")
                    st.rerun()
