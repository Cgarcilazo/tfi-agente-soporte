# Decisiones técnicas

## Agente único y no multiagente

El problema es un diagnóstico secuencial sobre un solo cliente: identificar, descartar causas administrativas y de red, revisar el equipo y proponer una acción. No hay subtareas independientes que ganen algo corriendo en paralelo ni dominios distintos que pidan contextos aislados. Un supervisor con especialistas agregaría llamadas al LLM, latencia y puntos de falla sin mejorar la decisión. La guía del TFI pide no sumar agentes por complejidad.

## Validar la intención antes de actuar

El primer nodo del grafo (`intent_gate`) clasifica el mensaje en `sin_servicio`, `consulta_soporte` o `fuera_de_alcance` antes de que el agente toque la cuenta. Sin este paso, un texto cualquiera con un documento válido arrancaba el diagnóstico completo: consultaba la cuenta, las fallas y el módem, y podía proponer un reinicio.

- Con Gemini usa structured output con el schema `IntentResult` (intención, confianza, motivo). Sin LLM usa reglas por palabras clave alineadas con la política de referencia.
- Una confianza menor a 0,6 cuenta como fuera de alcance: ante la duda se le pide al cliente que explique, en lugar de revisar su cuenta.
- Un mensaje fuera de alcance termina sin llamar a ninguna tool y cuesta una sola llamada corta al LLM.
- Si el clasificador falla, la conversación sigue al agente (falla abierta). La skill tiene la misma regla de `fuera_de_alcance` como respaldo, y el agente no puede actuar sin aprobación de todas formas.

## La decisión es del modelo y el control es del código

- El modelo (Gemini) elige qué tool llamar en cada paso, con `function_calling_config.mode = ANY`: cada turno es una tool o `finalizar`. Así la salida siempre es estructurada y el cierre trae una resolución de un enum.
- El código valida cada llamada: que la tool exista, que la skill la habilite y que los argumentos cumplan el schema Pydantic. También aplica la política (las acciones con efecto solo sobre el cliente identificado) y pausa las acciones con efecto.
- Un error de argumentos o de política vuelve al modelo como observación para que corrija; no corta la conversación.
- Un presupuesto de pasos (`MAX_STEPS`) evita loops.

## Modelo: `gemini-3.1-flash-lite`

Es el modelo de referencia del curso. Las decisiones son cortas (elegir una tool entre 8 con argumentos simples) y no requieren un modelo grande. Con `temperature=0` y el procedimiento de la skill en el system prompt alcanza. El costo medido está en los resultados de evaluación.

El planner es reemplazable: `ScriptedPlanner` implementa la misma skill como código, sin LLM. No es el agente evaluado. Sirve para correr tests y CI sin claves ni costo, y como política de referencia contra la que comparar al modelo.

## Sin RAG vectorial

La base de conocimiento son 5 secciones cortas. Una búsqueda léxica por sección (`buscar_base_conocimiento`) alcanza, y un índice vectorial no mejoraría nada a este tamaño. Los datos del cliente no son documentos: salen de las tools en tiempo real.

## Persistencia

- **Estado de ejecución:** checkpointer `SqliteSaver` de LangGraph, un thread por conversación. Una conversación pausada esperando aprobación sobrevive a un reinicio de la API; lo prueba `test_conversation_resumes_from_checkpoint_in_a_new_service_instance`, que crea otra instancia del servicio sobre los mismos archivos SQLite.
- **Memoria entre sesiones:** `memory.sqlite` guarda las conversaciones cerradas por cliente. `buscar_cliente` devuelve los últimos 3 casos, así el agente sabe, por ejemplo, que ayer ya se reinició el módem.
- **Auditoría:** cada decisión humana queda con la acción propuesta, los argumentos finales, quién decidió y el comentario.
- SQLite es suficiente para un proceso. Con varias réplicas de la API habría que pasar a Postgres (`langgraph-checkpoint-postgres`).

## Human-in-the-Loop

- Las acciones con efecto (`reiniciar_modem`, `crear_ticket`) se marcan en el registro de tools y siempre se pausan con `interrupt()`. No depende de que el modelo lo pida.
- El operador puede aprobar, modificar (los argumentos editados se vuelven a validar y a pasar por la política) o rechazar. Un rechazo vuelve al modelo como observación y la conversación termina en `escalado_humano`.
- La decisión lleva el `action_id` de la propuesta. Una decisión vieja o repetida responde 409. Las decisiones sobre una misma conversación se procesan de a una (bloqueo por conversación), así que dos aprobaciones simultáneas ejecutan la acción una sola vez (`test_concurrent_decisions_execute_the_action_once`).
- Si algo falla después de ejecutar la acción (por ejemplo, el backend responde algo inesperado), el error queda como observación (`error_type=error_interno`) y la propuesta se cierra: no queda pendiente para ejecutarse otra vez.
- El nodo `human_review` no tiene efectos antes del `interrupt()`, porque LangGraph lo vuelve a ejecutar desde el principio al retomar.

## Integración externa: MCP y API de sysbrazo

- Por defecto, en Docker, las tools hablan con un **servidor MCP** (`sysbrazo-mock`) que imita la API de soporte de sysbrazo con datos sintéticos. Cualquiera puede correr el proyecto sin acceso a la infraestructura de la empresa.
- El mismo contrato (`SupportBackend`) lo cumple un **adaptador HTTP a sysbrazo** (`BACKEND=sysbrazo`). Usa los endpoints que ya consumen los bots (Basic Auth `fibrazochat`/`botmaker`). El estado del módem sale de una ruta interna de sysbrazo que se configura con `SYSBRAZO_ONU_STATUS_PATH` y no se publica en el repositorio.
- En el adaptador real, las escrituras son dry-run salvo `SYSBRAZO_ALLOW_WRITES=true`.
- El reinicio de módem en sysbrazo solo existe para la sesión de portal del cliente. Sin `SYSBRAZO_PORTAL_TOKEN`, la tool responde "no disponible" (`error_type=no_disponible`) y el agente deriva el caso a un asesor en lugar de suponer que se reinició.
- Las tools distinguen "no encontré" (`found=false`) de "no pude consultar" (`error_type=fuente_no_disponible`). Con una fuente caída, el agente no supone el resultado.

## Seguridad

- El texto del cliente es un dato: la skill lo dice y la política lo impone en código.
  - El documento del formulario es el único que se puede consultar; si no hay formulario, solo el primer documento que se identifique.
  - Toda tool que recibe `client_id`, de lectura o con efecto, solo acepta el cliente identificado.
  - Un mensaje que pide actuar sobre otro documento o cliente termina en `tool_rejected` sin llegar al backend. La política la prueban `test_policy_blocks_lookups_reads_and_actions_on_other_clients` (un modelo que intenta consultar otro documento, leer otro cliente y reiniciar otro módem: las tres llamadas se rechazan sin llegar al backend) y los tests de `check_client_policy` en `tests/test_tools.py`. `test_document_in_the_message_does_not_change_the_client` verifica además que la política de referencia use el documento del formulario.
- No hay credenciales en el repositorio: `.env` está en `.gitignore`, y `.env.example` solo tiene nombres de variables.
- Los datos del mock son sintéticos.
