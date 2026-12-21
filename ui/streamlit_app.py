"""Streamlit UI: the customer chat and the operator approval queue, both over the HTTP API.

Run: streamlit run ui/streamlit_app.py   (API_URL defaults to http://127.0.0.1:8010)
"""
from __future__ import annotations

import json
import os

import requests
import streamlit as st

from validation import normalize_document, validate_decision, validate_start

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

TOOL_LABELS = {"reiniciar_modem": "Reiniciar módem", "crear_ticket": "Crear ticket"}
PRIORITY_LABELS = {"alta": "Alta", "media": "Media", "baja": "Baja"}
CATEGORY_LABELS = {
    "sin_navegacion": "Sin navegación",
    "sin_potencia_losi": "Sin potencia (LOSI)",
    "senal_degradada": "Señal degradada",
    "corte_drop_externo": "Corte de drop externo",
    "corte_drop_interno": "Corte de drop interno",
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
        message = st.text_area("Contanos qué pasa *", "No tengo internet desde ayer a la noche.", max_chars=1000)
        document_id = st.text_input("Documento del titular", "1010101010", max_chars=24,
                                    help="Necesario para revisar tu conexión. Podés escribirlo con o sin puntos.")
        phone = st.text_input("Teléfono de contacto (opcional)", "", max_chars=20)
        st.caption("* Campo obligatorio")
        submitted = st.form_submit_button("Enviar")
    if submitted:
        form = validate_start(message, document_id, phone)
        if not form.ok:
            labels = {"message": "Mensaje", "document_id": "Documento", "contact_phone": "Teléfono"}
            st.error("Revisá estos campos antes de enviar:\n\n" +
                     "\n".join(f"- **{labels[field]}:** {error}" for field, error in form.errors.items()))
        else:
            with st.spinner("El agente está revisando tu servicio..."):
                st.session_state["view"] = api("POST", "/conversations", json=form.payload)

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
    reviewer = st.text_input("Operador *", "operador.demo", max_chars=80)
    flash = st.session_state.pop("operator_flash", None)
    if flash:
        st.success(flash)
    overview = api("GET", "/approvals") or {"total": 0, "items": [], "counts": {}}
    counts = overview["counts"]
    by_tool, by_priority, by_category = (counts.get("por_tipo", {}), counts.get("por_prioridad", {}),
                                         counts.get("por_categoria", {}))

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Pendientes", overview["total"])
    m2.metric("Prioridad alta", by_priority.get("alta", 0))
    m3.metric("Reinicios de módem", by_tool.get("reiniciar_modem", 0))
    m4.metric("Tickets", by_tool.get("crear_ticket", 0))

    f1, f2, f3 = st.columns([2, 2, 1])
    tools = f1.pills("Tipo de acción", list(TOOL_LABELS), selection_mode="multi", key="f-tool",
                     format_func=lambda k: f"{TOOL_LABELS[k]} ({by_tool.get(k, 0)})")
    priorities = f2.pills("Prioridad", list(PRIORITY_LABELS), selection_mode="multi", key="f-prio",
                          format_func=lambda k: f"{PRIORITY_LABELS[k]} ({by_priority.get(k, 0)})")
    document_filter = f3.text_input("Documento", key="f-doc", placeholder="Ej.: 1040")
    categories = []
    if not tools or "crear_ticket" in tools:
        categories = st.pills("Categoría de ticket", list(CATEGORY_LABELS), selection_mode="multi", key="f-cat",
                              format_func=lambda k: f"{CATEGORY_LABELS[k]} ({by_category.get(k, 0)})")
    if st.button("Actualizar"):
        st.rerun()

    params = {"tool": tools or None, "prioridad": priorities or None, "categoria": categories or None,
              "document_id": normalize_document(document_filter) or None}
    if params["document_id"] and not params["document_id"].isalnum():
        st.warning("El filtro de documento admite solo letras y números (los puntos y guiones se ignoran).")
        params["document_id"] = None
    queue = api("GET", "/approvals", params={k: v for k, v in params.items() if v}) or {"items": []}
    if not overview["total"]:
        st.write("No hay acciones pendientes de aprobación.")
    elif not queue["items"]:
        st.write("Ninguna acción pendiente coincide con los filtros.")
    else:
        st.caption(f"Mostrando {len(queue['items'])} de {overview['total']} · ordenadas por prioridad y antigüedad")

    for item in queue["items"]:
        detail = api("GET", f"/conversations/{item['thread_id']}")
        if not detail or not detail["pending_action"]:
            continue
        action = detail["pending_action"]
        with st.container(border=True):
            title = f"{TOOL_LABELS[item['tool']]} · prioridad {item['prioridad']} · documento {item['document_id'] or '-'}"
            st.subheader(title)
            category = CATEGORY_LABELS.get(item["categoria"], "") if item["categoria"] else ""
            st.caption(" · ".join(x for x in [category, item["thread_id"], action["action_id"],
                                                f"propuesta {action['proposed_at']}"] if x))
            st.json(action["args"])
            with st.expander("Evidencia que juntó el agente"):
                show_timeline(detail)
            edited = st.text_area("Argumentos (para modificar)", json.dumps(action["args"], ensure_ascii=False, indent=2),
                                  key=f"args-{action['action_id']}")
            comment = st.text_input("Comentario (obligatorio para rechazar o aprobar con cambios)",
                                    key=f"comment-{action['action_id']}", max_chars=500)
            c1, c2, c3 = st.columns(3)
            chosen = None
            if c1.button("Aprobar", key=f"ok-{action['action_id']}", type="primary"):
                chosen = "approve"
            if c2.button("Aprobar con cambios", key=f"edit-{action['action_id']}"):
                chosen = "edit"
            if c3.button("Rechazar", key=f"no-{action['action_id']}"):
                chosen = "reject"
            decision = None
            if chosen:
                form = validate_decision(chosen, reviewer, comment, edited, action["args"])
                if form.ok:
                    decision = form.payload
                else:
                    st.error("No se envió la decisión:\n\n" + "\n".join(f"- {e}" for e in form.errors.values()))
            if decision:
                payload = {"action_id": action["action_id"], **decision}
                with st.spinner("Ejecutando la decisión..."):
                    result = api("POST", f"/conversations/{item['thread_id']}/decision", json=payload)
                if result:
                    label = RESOLUTION_LABELS.get(result["resolution"], result["resolution"])
                    st.session_state["operator_flash"] = (
                        f"Decisión registrada sobre {TOOL_LABELS[item['tool']]} (documento {item['document_id'] or '-'}). "
                        f"Resultado: {label}. {result.get('final_message') or ''}"
                    )
                    st.rerun()
