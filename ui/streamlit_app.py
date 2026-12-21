"""Streamlit UI: the customer chat and the operator approval queue, both over the HTTP API.

Run: streamlit run ui/streamlit_app.py   (API_URL defaults to http://127.0.0.1:8010)
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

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


# Long calls (the agent can wait minutes on Gemini's rate limit) run in a worker thread:
# the page keeps refreshing, shows progress, and no timeout or click discards the answer.
JOB_TIMEOUT_SECONDS = 900
REFRESH_SECONDS = 2


@st.cache_resource
def _executor() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=4, thread_name_prefix="api-call")


def call_api(method: str, path: str, timeout: float = JOB_TIMEOUT_SECONDS, **kwargs):
    """Thread-safe API call (no Streamlit calls). Returns (status_code | None, json | error text)."""
    try:
        response = requests.request(method, f"{API_URL}{path}", timeout=timeout, **kwargs)
    except requests.RequestException as exc:
        return None, f"La API no responde en {API_URL}: {exc}"
    if response.status_code >= 400:
        return response.status_code, response.text
    return response.status_code, response.json()


def start_job(key: str, method: str, path: str, payload: dict, **meta) -> None:
    st.session_state[key] = {
        "future": _executor().submit(call_api, method, path, json=payload),
        "started": time.time(),
        "started_utc": (datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat(timespec="seconds"),
        **meta,
    }


def running_conversation(job: dict) -> dict | None:
    """The conversation a running start job created, read live from the API (progress so far)."""
    status, rows = call_api("GET", "/conversations", timeout=10, params={"status": "running"})
    if status != 200:
        return None
    mine = [r for r in rows if r["created_at"] >= job["started_utc"]
            and (not job.get("document_id") or r["document_id"] == job["document_id"])]
    if not mine:
        return None
    latest = max(mine, key=lambda r: r["created_at"])
    status, view = call_api("GET", f"/conversations/{latest['thread_id']}", timeout=10)
    return view if status == 200 else None


def waiting_note(job: dict, what: str) -> None:
    elapsed = int(time.time() - job["started"])
    st.info(f"{what}… {elapsed} s. Cada paso del agente consulta a Gemini; con el plan gratuito, si se alcanza "
            "el límite de pedidos por minuto, el agente espera y reintenta. La pantalla se actualiza sola.")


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
        elif "start_job" not in st.session_state:
            st.session_state.pop("view", None)
            start_job("start_job", "POST", "/conversations", form.payload, document_id=form.payload["document_id"])

    job = st.session_state.get("start_job")
    if job and job["future"].done():
        status, data = job["future"].result()
        del st.session_state["start_job"]
        if status == 201:
            st.session_state["view"] = data
        else:
            st.error(f"No se pudo completar la consulta: {data}")
        job = None
    if job:
        waiting_note(job, "El agente está revisando tu servicio")
        live = running_conversation(job)
        if live:
            st.caption(f"Conversación `{live['thread_id']}` · intención detectada: **{live.get('intent') or 'clasificando…'}**")
            show_timeline(live)

    view = None if job else st.session_state.get("view")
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
    decision_job = st.session_state.get("decision_job")
    if decision_job and decision_job["future"].done():
        status, result = decision_job["future"].result()
        del st.session_state["decision_job"]
        if status == 200:
            label = RESOLUTION_LABELS.get(result["resolution"], result["resolution"])
            st.session_state["operator_flash"] = (f"Decisión registrada sobre {decision_job['label']}. "
                                                  f"Resultado: {label}. {result.get('final_message') or ''}")
        else:
            st.error(f"No se pudo registrar la decisión ({status}): {result}")
        decision_job = None
    if decision_job:
        waiting_note(decision_job, f"Ejecutando la decisión sobre {decision_job['label']}")
    flash = st.session_state.pop("operator_flash", None)
    if flash:
        st.success(flash)
    busy = decision_job is not None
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
            if c1.button("Aprobar", key=f"ok-{action['action_id']}", type="primary", disabled=busy):
                chosen = "approve"
            if c2.button("Aprobar con cambios", key=f"edit-{action['action_id']}", disabled=busy):
                chosen = "edit"
            if c3.button("Rechazar", key=f"no-{action['action_id']}", disabled=busy):
                chosen = "reject"
            decision = None
            if chosen:
                form = validate_decision(chosen, reviewer, comment, edited, action["args"])
                if form.ok:
                    decision = form.payload
                else:
                    st.error("No se envió la decisión:\n\n" + "\n".join(f"- {e}" for e in form.errors.values()))
            if decision and not busy:
                payload = {"action_id": action["action_id"], **decision}
                start_job("decision_job", "POST", f"/conversations/{item['thread_id']}/decision", payload,
                          label=f"{TOOL_LABELS[item['tool']]} (documento {item['document_id'] or '-'})")
                st.rerun()

# While the agent or a decision is still running, refresh the page to show progress.
if "start_job" in st.session_state or "decision_job" in st.session_state:
    time.sleep(REFRESH_SECONDS)
    st.rerun()
