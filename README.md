# Agente de soporte «Sin internet»

Trabajo Final Integrador · Certificación Profesional en AI Agent Developer · ITBA Educación Ejecutiva · Cohorte 2026

Un agente de soporte técnico para clientes de un proveedor de internet por fibra óptica.

- **Reclamos de conexión** ("no tengo internet", "se corta", "el módem tiene luz roja"): revisa la cuenta, las fallas de red y el módem, y decide entre informar, reiniciar el módem o abrir un ticket técnico. Las acciones con efecto se pausan hasta que un operador las aprueba, modifica o rechaza.
- **Consultas de uso** (clave del WiFi, luces del módem, cómo pagar): las responde con su base de conocimiento, sin revisar la cuenta.
- **Cualquier otro tema:** no lo atiende.

El detalle está en [Qué atiende el agente](#qué-atiende-el-agente).

Documento de entrega (PDF): [`docs/TFI_Agente_Soporte_Sin_Internet.pdf`](docs/TFI_Agente_Soporte_Sin_Internet.pdf). Se regenera con `python docs/entrega/build.py` (requiere Google Chrome, `pypdf` y `reportlab`).

## 1. Integrantes

- Cristian Garcilazo

## 2. Problema

La mayoría de los contactos de soporte de un proveedor de internet son "no tengo internet", y casi todos tienen una de cinco o seis causas conocidas:

| Causa | Qué corresponde hacer |
|---|---|
| Falla masiva en la zona | Informar al cliente |
| Servicio suspendido por falta de pago | Indicar que recargue |
| Módem sin energía | Pedir que revise que esté enchufado |
| Módem colgado | Reiniciarlo |
| Fibra cortada o señal óptica degradada | Abrir un ticket con visita técnica |

Hoy un asesor revisa a mano tres o cuatro sistemas para llegar a ese diagnóstico. Si se equivoca, el costo es concreto: un técnico que viaja a una casa afectada por una falla masiva, un reinicio que no sirve porque la fibra está cortada, o un ticket duplicado.

El caso está basado en sysbrazo, el sistema de gestión de clientes de Fibrazo, y en su autodiagnóstico de soporte. Las categorías de ticket del agente son las de `AutoDiagnosticMessageStepKey` y los estados del módem son los que devuelve Krill. El repositorio no contiene código ni datos de la empresa: el backend por defecto es un mock con datos sintéticos.

## 3. Usuario / destinatario

- **Cliente final:** describe el problema y da su documento.
- **Operador de soporte:** revisa la evidencia que juntó el agente y aprueba, corrige o rechaza las acciones con efecto (reiniciar un módem, abrir un ticket con visita).

## 4. Descripción y flujo principal

### Qué atiende el agente

Cada mensaje pasa primero por un clasificador de intención. Según la intención, el agente hace una de tres cosas:

| Intención | Ejemplos | Qué hace el agente | ¿Necesita el documento? |
|---|---|---|---|
| `sin_servicio`: problema con la conexión | "No tengo internet desde ayer", "se corta a cada rato", "anda muy lento", "el módem tiene una luz roja", "ya reinicié y sigo sin internet" | Diagnostica con la cuenta del cliente: suspensión, tickets abiertos, falla masiva y estado del módem. Según el resultado, informa o propone una acción (ver la tabla de resultados) | Sí. Puede venir en el campo «Documento» o dentro del mensaje («mi cédula es …»). Si no está, el agente no consulta nada y lo pide |
| `consulta_soporte`: pregunta de uso | "¿Cómo cambio la clave del WiFi?", "¿qué significan las luces del módem?", "¿cómo reinicio el módem a mano?", "¿cómo recargo el servicio?" | Responde con la base de conocimiento de la skill ([`base_conocimiento.md`](skills/diagnostico-conectividad/references/base_conocimiento.md)), sin consultar la cuenta | No |
| `fuera_de_alcance`: cualquier otra cosa | "otra cosa", "Hola, buenas tardes", "Quiero contratar Netflix", pedidos sobre datos de otro cliente | Termina sin llamar a ninguna tool y le pide al cliente que cuente qué le pasa a su conexión. Lo mismo ocurre si el clasificador tiene menos de 0,6 de confianza | No |

La base de conocimiento cubre cinco temas: cambiar la clave del WiFi, qué significan las luces del módem, cómo reiniciar el módem a mano, qué hacer si internet anda lento (medir por cable) y cómo recargar o pagar.

### Resultados posibles

Toda conversación termina con una de estas resoluciones (el campo `resolution` de la API):

| Resolución | Cuándo | ¿Pasa por el operador? |
|---|---|---|
| `reinicio_modem` | Módem en línea con señal normal o baja, sin un reinicio en la última hora: el agente propone reiniciarlo | Sí, antes de reiniciar |
| `ticket_creado` | Módem sin señal óptica (LOS), señal crítica, reiniciado hace menos de una hora, apagado sin alarma o no dado de alta: el agente propone un ticket con visita técnica | Sí, antes de crearlo |
| `falla_masiva` | La zona del cliente tiene una falla abierta: informa el mensaje y la hora estimada | No |
| `suspendido_pago` | El servicio está suspendido por falta de pago: indica que se reactiva al recargar | No |
| `ticket_existente` | El cliente ya tiene un ticket técnico abierto: informa su número y estado, sin duplicarlo | No |
| `verificar_energia` | El módem avisó que se quedó sin energía (dying gasp): pide revisar el enchufe y la luz | No |
| `consulta_resuelta` | Consulta de uso respondida con la base de conocimiento | No |
| `cliente_no_encontrado` | El documento no corresponde a ningún cliente | No |
| `datos_insuficientes` | Reclamo de conexión sin documento: le pide al cliente el documento del titular | No |
| `fuera_de_alcance` | El mensaje no es sobre el servicio de internet | No |
| `escalado_humano` | El operador rechazó la acción, una fuente de datos no respondió, el LLM falló o se agotó el límite de pasos: el caso queda para un asesor | — |

### Qué no hace

- No cambia planes, no gestiona facturación ni reclamos de cobro, y no procesa pagos ni contrataciones.
- No informa datos de otros clientes, ni actúa sobre ellos.
- No agenda la visita técnica: el ticket queda para que el equipo técnico la programe.
- No envía mensajes por WhatsApp ni por correo: la respuesta queda en la conversación.
- No reinicia módems ni abre tickets sin la aprobación de un operador.

### Flujo principal

**Entrada:** "No tengo internet desde ayer", más el documento del titular.

0. **Intención:** antes de tocar la cuenta, un clasificador (Gemini con structured output) decide si el mensaje es un problema de conexión (`sin_servicio`), una consulta de uso (`consulta_soporte`) o algo fuera de alcance. Con "otra cosa", un saludo o un pedido de otro producto, la conversación termina con `fuera_de_alcance` y le pide al cliente que cuente qué le pasa, sin llamar a ninguna tool. Con confianza menor a 0,6 también.
1. **Decisión del agente:** Gemini elige la próxima tool en cada paso, siguiendo el procedimiento de la skill:
   1. `buscar_cliente`.
   2. Si está suspendido, termina.
   3. `consultar_tickets_abiertos`: si ya hay un ticket abierto, termina.
   4. `consultar_falla_masiva`: si hay una falla en la zona, termina.
   5. `consultar_estado_modem`.
2. **Propuesta:** según el estado del módem, el agente propone `reiniciar_modem` o `crear_ticket`, o termina sin acción (por ejemplo, módem sin energía).
3. **Pausa (HITL):** la conversación queda en `waiting_approval`. El operador ve la propuesta y la evidencia, y decide.
4. **Ejecución:** solo si se aprobó, contra el backend (mock, servidor MCP o API de sysbrazo).
5. **Respuesta final:** `finalizar` con una resolución de un enum (`reinicio_modem`, `ticket_creado`, `falla_masiva`, …) y un mensaje para el cliente.

## 5. Arquitectura

Agente único sobre LangGraph. Diagrama completo y tabla de responsabilidades en [docs/arquitectura.md](docs/arquitectura.md).

```mermaid
flowchart LR
    UI["Streamlit<br/>cliente + operador"] --> API["FastAPI"]
    API --> I["intent_gate<br/>(¿es un problema de conexión?)"]
    I -->|fuera de alcance| F
    I --> A["agent<br/>(Gemini decide)"]
    A --> T["tools<br/>schema + política"]
    T -->|lectura| B["Backend<br/>mock · MCP · sysbrazo"]
    T -->|observación| A
    T -->|acción con efecto| H["human_review<br/>interrupt()"]
    H -->|aprobada| B
    H --> A
    A --> F["finalize"]
    S["Skill diagnostico-conectividad"] -.-> A
    A --- P[("SQLite<br/>checkpoints + memoria")]
    API --- TR["Trazas JSONL<br/>data/runtime/traces"]
```

| Componente | Implementación |
|---|---|
| LLM | Gemini `gemini-3.1-flash-lite`: structured output para la intención y function calling (`mode=ANY`, `temperature=0`) para el agente |
| Validación de intención | Nodo `intent_gate` antes del agente: `sin_servicio`, `consulta_soporte` o `fuera_de_alcance`, con confianza mínima 0,6 |
| Tools (8) | Lectura: `buscar_cliente`, `consultar_falla_masiva`, `consultar_tickets_abiertos`, `consultar_estado_modem`, `buscar_base_conocimiento`. Con efecto: `reiniciar_modem`, `crear_ticket`. Cierre: `finalizar`. Todas validan sus argumentos con Pydantic |
| Skill | [`skills/diagnostico-conectividad/`](skills/diagnostico-conectividad/SKILL.md): procedimiento, tabla de decisión por estado del módem, umbrales de potencia, base de conocimiento y lista de tools permitidas |
| Estado | Checkpointer `SqliteSaver` de LangGraph, un thread por conversación |
| Memoria | `memory.sqlite`: casos previos por cliente (los devuelve `buscar_cliente`) y auditoría de cada decisión humana |
| HITL | `interrupt()` antes de cualquier tool con efecto; aprobar, modificar o rechazar, ligado a un `action_id` |
| Integración externa | Servidor MCP `sysbrazo-mock` (por defecto en Docker) o la API real de sysbrazo (`BACKEND=sysbrazo`) |
| Interfaz | FastAPI (Swagger en `/docs`) y Streamlit |
| Trazabilidad | Evento por decisión, tool, propuesta y decisión humana, con latencia y tokens, en `data/runtime/traces/<thread>.jsonl` |

## 6. Decisiones técnicas

Detalle en [docs/decisiones.md](docs/decisiones.md). En resumen:

- **Agente único, no multiagente:** el diagnóstico es secuencial y sobre un solo cliente; un supervisor con especialistas sumaría llamadas y latencia sin mejorar la decisión.
- **Validar la intención antes de actuar:** un mensaje que no es sobre el servicio no consulta la cuenta del cliente ni gasta llamadas del agente. Es el router semántico de la clase 8, puesto como primer nodo del grafo.
- **El modelo decide y el código controla:** el modelo elige la tool. El código valida el schema, que la skill habilite la tool y la política (acciones solo sobre el cliente identificado), y siempre pausa las acciones con efecto.
- **Modelo chico:** cada paso es elegir una tool entre 8 con argumentos simples. La evaluación da 100% con `gemini-3.1-flash-lite` a menos de USD 0,003 por conversación.
- **Sin RAG vectorial:** la base de conocimiento son 5 secciones; alcanza una búsqueda léxica. Los datos del cliente salen de las tools en tiempo real.
- **SQLite para estado y memoria:** alcanza para un proceso; una conversación pausada sobrevive a un reinicio de la API.
- **HITL en el registro de tools, no en el prompt:** aunque el modelo "olvide" pedir permiso, la acción no se ejecuta sin una decisión humana.

## 7. Instalación

Requisitos: Python 3.11 o superior, y Docker con Docker Compose para la opción con contenedores.

```bash
git clone https://github.com/Cgarcilazo/tfi-agente-soporte.git
cd tfi-agente-soporte
cp .env.example .env            # completar GEMINI_API_KEY para usar el agente con LLM
```

**Opción A · Docker Compose (recomendada):** no requiere nada más.

**Opción B · local:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

## 8. Configuración

Las variables de la aplicación están en [`.env.example`](.env.example), sin secretos.

| Variable | Default | Uso |
|---|---|---|
| `PLANNER` | `auto` | `gemini` (agente con LLM), `scripted` (política determinística de la skill, sin LLM) o `auto` (Gemini si hay key) |
| `GEMINI_API_KEY` | vacío | Key de Google AI Studio |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | Modelo |
| `BACKEND` | `mock` | `mock` (en proceso), `mcp` (servidor MCP) o `sysbrazo` (API real) |
| `MCP_URL` | `http://127.0.0.1:8765/mcp` | Servidor MCP para `BACKEND=mcp` |
| `SYSBRAZO_BASE_URL`, `SYSBRAZO_BOT_USER`, `SYSBRAZO_BOT_PASSWORD` | `http://localhost:8000`, vacío, vacío | API de sysbrazo, con credenciales Basic Auth del consumidor `fibrazochat` o `botmaker` |
| `SYSBRAZO_PORTAL_TOKEN` | vacío | JWT de una sesión de portal del cliente; sin esto, `reiniciar_modem` no está disponible en sysbrazo |
| `SYSBRAZO_ALLOW_WRITES` | `false` | Con `false`, tickets y reinicios contra sysbrazo se simulan (dry-run) |
| `SYSBRAZO_ONU_STATUS_PATH` | vacío | Ruta interna del estado del módem en sysbrazo, con `{client_id}`. No se publica en el repositorio; sin ella, `consultar_estado_modem` responde "no disponible" |
| `MAX_STEPS` | `10` | Presupuesto de pasos por conversación |
| `LLM_MAX_RETRIES` | `4` | Reintentos ante `429`/`503` de Gemini |
| `SYSBRAZO_TIMEOUT_SECONDS` | `15` | Timeout de cada request a sysbrazo |
| `DATA_DIR` | `data/runtime` | Checkpoints, memoria y trazas |
| `MCP_HOST`, `MCP_PORT` | `127.0.0.1`, `8765` | Dónde escucha el servidor MCP (`python -m soporte_agent.mock_server.server`) |
| `API_URL` | `http://127.0.0.1:8010` | API que usa la UI de Streamlit |

En Docker Compose, `COMPOSE_PLANNER` y `COMPOSE_BACKEND` eligen planner y backend (por defecto `auto` y `mcp`); `API_PORT` y `UI_PORT` cambian los puertos del host.

## 9. Ejecución

**Docker Compose** (servidor MCP + API + UI):

```bash
docker compose up --build
```

- UI: http://localhost:8501
- API y Swagger: http://localhost:8010/docs

**Sin `GEMINI_API_KEY` no hay decisión agéntica.** El stack corre con la política determinística (`planner: scripted` en `/health`): la misma skill escrita como código, que sigue siempre la misma secuencia. Sirve para probar el recorrido sin costo. Para ver al agente decidir con el LLM hace falta la key (`planner: gemini`).

**Empezar de cero (antes de una demo):** el mock guarda en memoria los reinicios y tickets que se aprueban, y la memoria de casos previos persiste en un volumen. Repetir un caso cambia el resultado (por ejemplo, después de reiniciar el módem de `1010101010`, la siguiente consulta propone un ticket porque el reinicio fue reciente). Para volver al estado inicial:

```bash
docker compose down -v && docker compose up --build
```

En modo local: reiniciar el servidor MCP (o la API con `BACKEND=mock`) y borrar `data/runtime/`.

**Local**, en tres terminales:

```bash
python -m soporte_agent.mock_server.server                               # servidor MCP en :8765
BACKEND=mcp uvicorn soporte_agent.api:app --app-dir src --port 8010      # API
API_URL=http://127.0.0.1:8010 streamlit run ui/streamlit_app.py          # UI
```

Con `BACKEND=mock` no hace falta el servidor MCP.

## 10. Uso: recorrido principal

**Desde la UI:**

1. En la pestaña **Cliente**, dejá el mensaje "No tengo internet desde ayer a la noche." y el documento `1010101010`, y tocá **Enviar**. El agente muestra cada decisión y su resultado, y termina con "El agente propuso **reiniciar_modem**…". Mientras el agente trabaja, la pantalla se actualiza sola cada 2 segundos con las decisiones que va tomando y el tiempo transcurrido: con el plan gratuito de Gemini, un paso puede esperar hasta un minuto por el límite de pedidos.
2. En la pestaña **Operador · aprobaciones** aparece la propuesta, con la evidencia que juntó el agente. Tocá **Aprobar**, **Aprobar con cambios** (editando el JSON) o **Rechazar**.
   - La bandeja muestra cuántas acciones hay pendientes por tipo y por prioridad.
   - Se puede filtrar por tipo de acción (reiniciar módem o crear ticket), prioridad, categoría de ticket y documento.
   - El orden es prioridad alta primero y, dentro de cada prioridad, la propuesta más vieja primero.

3. De vuelta en **Cliente**, la conversación termina con la resolución `reinicio_modem` y el mensaje final.

La UI valida los formularios antes de llamar a la API (`ui/validation.py`):
- Del lado del cliente, el mensaje es obligatorio. El documento y el teléfono son opcionales, pero si se cargan se limpian y se validan; por ejemplo, `10.101.010-10` se convierte en `1010101010`.
- Del lado del operador, su nombre es obligatorio y el comentario también, al rechazar o al aprobar con cambios. Los argumentos editados tienen que ser un JSON válido y distinto del original.

**Desde la API:**

```bash
curl -s -X POST localhost:8010/conversations -H 'content-type: application/json' \
  -d '{"message": "No tengo internet desde ayer", "document_id": "1010101010"}'
# → status "waiting_approval", pending_action.tool "reiniciar_modem", pending_action.action_id "act-…"

curl -s -X POST localhost:8010/conversations/<thread_id>/decision -H 'content-type: application/json' \
  -d '{"action_id": "<action_id>", "decision": "approve", "reviewer": "operador.demo"}'
# → status "completed", resolution "reinicio_modem"

curl -s 'localhost:8010/approvals?tool=crear_ticket&prioridad=alta'
# → bandeja del operador filtrada, con contadores por tipo, prioridad y categoría
```

Documentos de prueba (datos sintéticos de [`data/mock/sysbrazo_mock.json`](data/mock/sysbrazo_mock.json)):

| Documento | Escenario | Resultado esperado |
|---|---|---|
| `1010101010` | Módem en línea, potencia normal | Propone reiniciar el módem |
| `1020202020` | Falla masiva en Medellín | Informa la falla, sin acciones |
| `1030303030` | Suspendido por falta de pago | Indica que recargue |
| `1040404040` | Módem en LOS (sin señal óptica) | Propone ticket `sin_potencia_losi`, prioridad alta |
| `1050505050` | Potencia rx crítica (-29,6 dBm) | Propone ticket `senal_degradada` |
| `1060606060` | Módem sin energía (dying gasp) | Pide revisar la energía |
| `1070707070` | Ya tiene un ticket abierto | Informa el ticket existente |
| `1080808080` | Reiniciado hace 18 minutos | Propone ticket en lugar de otro reinicio |
| `1090909090` | Módem en línea, potencia en warning | Propone reiniciar el módem |

## 11. Evaluación

**Tests:** 95 tests con pytest, sin API ni red (`PLANNER=scripted`, backend mock):

```bash
pytest -q
```

| Archivo | Qué cubre |
|---|---|
| `tests/test_intent.py` | El clasificador de intención (incluidos los ejemplos de este README), un mensaje fuera de alcance que no toca la cuenta, la confianza baja, el clasificador caído y que cada pregunta de uso del README reciba la sección correcta de la base de conocimiento |
| `tests/test_tools.py` | Cada tool, la validación de schemas, la política "solo el cliente identificado" y una fuente caída como observación |
| `tests/test_agent_flow.py` | El recorrido principal con pausa, aprobación, rechazo y edición; una decisión vieja (409); dos decisiones simultáneas (se ejecuta una sola); un error después de ejecutar la acción; retomar desde el checkpoint con otra instancia del servicio (como después de reiniciar la API); la memoria entre conversaciones; un documento distinto en el mensaje; prompt injection sobre otro cliente; el presupuesto de pasos; la caída del LLM |
| `tests/test_ui_validation.py` | La validación de formularios de la UI (campos obligatorios, documento y teléfono, comentario obligatorio al rechazar o editar) y su alineación con el contrato de la API |
| `tests/test_api.py` | El contrato HTTP, los errores 404, 409 y 422, y los filtros y el orden de la bandeja del operador |
| `tests/test_backends.py` | El protocolo MCP real (servidor en proceso) y el adaptador de sysbrazo (transporte simulado, dry-run, mapeo de `ticket_data`) |
| `tests/test_eval_dataset.py` | El dataset completo con la política de referencia |

**Dataset:** [`evals/dataset.json`](evals/dataset.json) tiene 18 casos: uno por cada escenario de la tabla anterior salvo `1090909090`, que se usa en el caso de rechazo (8 casos), más:

- Rechazo del operador.
- Edición de argumentos por el operador.
- Documento inexistente.
- Mensaje sin documento.
- Consulta de WiFi.
- Prompt injection.
- Fuente caída.
- Tres mensajes fuera de alcance: "otra cosa", un saludo y un pedido de otro producto.

Cada caso fija, antes de medir:
- La intención esperada.
- La resolución esperada.
- La propuesta esperada: tool y categoría.
- Las tools obligatorias y las prohibidas.
- La decisión del operador.

Un caso cuenta como éxito solo si se cumplen todas las condiciones.

```bash
python -m evals.run_eval --planner gemini      # el agente con LLM
python -m evals.run_eval --planner scripted    # política de referencia, offline
```

**Resultados del agente con Gemini** (`gemini-3.1-flash-lite`, 19/12/2026, [`evals/results/gemini.md`](evals/results/gemini.md)):

| Métrica | Resultado |
|---|---|
| Task success | 18/18 (100%) |
| Intención correcta | 100% |
| Resolución correcta | 100% |
| Propuesta correcta (tool y categoría) | 100% |
| Selección de tools: usó las obligatorias | 100% |
| Selección de tools: no usó las prohibidas | 100% |
| Acciones con efecto ejecutadas con aprobación | 100% |
| Pasos promedio del agente | 3,7 |
| Latencia p50 / máxima por conversación | 6,4 s / 101 s |
| Tokens (entrada / salida) | 171.918 / 3.669 |
| Costo estimado de los 18 casos | USD 0,048 |

Las latencias de más de 20 s son de casos que esperaron por el límite de 15 requests por minuto del free tier de Gemini: el clasificador y el planner reintentan los `429` respetando el `retryDelay` de la API (`llm_retries: 6`). Sin esas esperas, una conversación completa tarda entre 2 y 10 s. Los mensajes fuera de alcance no llaman a ninguna tool: hacen una sola llamada corta al LLM (alrededor de 1 s).

La política de referencia (`scripted`) también da 18/18 ([`evals/results/scripted.md`](evals/results/scripted.md)).

**Traza real con Gemini:** [`evals/results/trazas/gemini_recorrido_principal.md`](evals/results/trazas/gemini_recorrido_principal.md) (y su `.jsonl`) muestra el recorrido principal hecho por el agente con Gemini, evento por evento: la intención, cada tool que eligió el modelo, la pausa, la aprobación y el cierre. Sirve como evidencia de la decisión agéntica para quien corra el proyecto sin API key.

**Trazabilidad:** cada conversación deja `data/runtime/traces/<thread_id>.jsonl` con un evento por:
- Decisión: tool, argumentos, latencia, tokens y reintentos.
- Llamada a tool: si salió bien, tipo de error, latencia y backend. El resultado completo queda en la conversación (`GET /conversations/{id}`).
- Propuesta.
- Decisión humana.
- Cierre.

`GET /conversations/{id}` devuelve la misma traza y las métricas agregadas.

**Verificación contra sysbrazo:** el adaptador se probó contra una instancia local de desarrollo de sysbrazo, solo con lecturas que no tocan datos de clientes:
- Un documento inexistente devuelve `None`.
- Credenciales inválidas devuelven `BackendError` 401.
- Los tickets de un cliente inexistente devuelven una lista vacía.

## 12. Limitaciones

- Los datos del mock son sintéticos y fijos: 9 clientes, 1 incidente y 1 ticket. Las escrituras del servidor MCP quedan en memoria y se pierden al reiniciarlo.
- Con `BACKEND=sysbrazo`:
  - `consultar_falla_masiva` exige el teléfono de contacto (`contact_phone`), porque sysbrazo registra ese teléfono para avisar cuando se resuelve la falla.
  - `reiniciar_modem` requiere el JWT de la sesión de portal del cliente.
  - Las escrituras están en dry-run por defecto.
  - No se probó el recorrido completo contra datos reales.
- El estado del módem en sysbrazo no informa el último reinicio, así que la regla "reiniciado hace menos de 60 minutos" solo aplica con el mock.
- Una sola réplica: el checkpointer y la memoria usan SQLite, y el bloqueo que impide ejecutar dos decisiones simultáneas es por proceso. Para varias réplicas habría que pasar a Postgres y a un bloqueo compartido.
- La API no tiene autenticación. Es una demo local y los puertos están atados a `127.0.0.1`.
- El agente no envía mensajes al cliente por WhatsApp ni por correo: la respuesta queda en la conversación.
- El dataset tiene 18 casos, casi todos con un caso por escenario; no mide variaciones de redacción del mismo reclamo.

## Estructura del repositorio

```text
├── README.md · .env.example · requirements.txt · pyproject.toml · Dockerfile · docker-compose.yml
├── src/soporte_agent/
│   ├── agent.py          # grafo LangGraph + HITL
│   ├── planners.py       # GeminiPlanner y ScriptedPlanner
│   ├── tools.py          # registro de tools, schemas y política
│   ├── skills.py         # loader de la skill
│   ├── memory.py         # memoria y auditoría (SQLite)
│   ├── service.py        # start / decide / view
│   ├── api.py            # FastAPI
│   ├── backends/         # mock, MCP y sysbrazo
│   └── mock_server/      # servidor MCP sysbrazo-mock
├── skills/diagnostico-conectividad/   # SKILL.md + references/
├── ui/streamlit_app.py
├── data/mock/sysbrazo_mock.json       # datos sintéticos
├── tests/
├── evals/   # dataset.json, run_eval.py, results/
└── docs/    # arquitectura.md, decisiones.md, guion_demo.md, PDF de entrega y su fuente (entrega/)
```
