# Guion de la demo (3 a 5 minutos)

Preparación: `docker compose down -v && docker compose up --build` con `GEMINI_API_KEY` en `.env` (el `down -v` vuelve los datos del mock y la bandeja al estado inicial; sin eso, un ensayo previo cambia los resultados). Abrir la UI (http://localhost:8501) y Swagger (http://localhost:8010/docs) en dos pestañas. En `/health` se tiene que ver `planner: gemini` y `backend: mcp`.

## 1. El problema (30 s)

"No tengo internet" es el reclamo más frecuente de un proveedor de fibra, y tiene pocas causas conocidas: una falla masiva, una suspensión por pago, el módem sin energía o colgado, o la fibra cortada. El agente hace el diagnóstico que hoy hace un asesor consultando tres o cuatro sistemas, y deja las acciones con efecto en manos de un operador.

## 2. Recorrido principal con HITL (2 min)

1. Pestaña **Cliente**: el mensaje "No tengo internet desde ayer a la noche." con el documento `1010101010`, y **Enviar**.
2. Mostrar las decisiones del agente en orden: `buscar_cliente` → `consultar_tickets_abiertos` → `consultar_falla_masiva` → `consultar_estado_modem`. Abrir el resultado del módem: en línea, potencia -19,8 dBm `ok`.
3. El agente propone `reiniciar_modem` con su motivo, y la conversación queda **esperando aprobación**: el reinicio todavía no se ejecutó.
4. Pestaña **Operador**: la propuesta, la evidencia que juntó el agente y los tres botones. **Aprobar**.
5. Volver a **Cliente**: resolución "Módem reiniciado", el mensaje final y las métricas (pasos, latencia, tokens).

## 3. Una decisión distinta del agente (1 min)

- Mensaje "otra cosa" con el documento `1010101010`: el paso de intención lo marca `fuera_de_alcance` y la conversación termina pidiendo que cuente el problema, sin consultar la cuenta.
- Documento `1040404040` (módem en LOS): el agente **no** propone reiniciar; propone un ticket `sin_potencia_losi` de prioridad alta. En el Operador, **Aprobar con cambios** editando la descripción y escribiendo un comentario (es obligatorio para editar).
- Documento `1020202020` (falla masiva en Medellín): informa la falla y la hora estimada, sin proponer ninguna acción.

## 4. Calidad y trazabilidad (1 min)

- En la terminal, `docker compose exec api pytest -q`: 85 tests en verde.
- Mostrar `evals/results/gemini.md`: 18 casos, task success 100%, intención 100%, selección de tools 100% y HITL respetado 100%, a USD 0,048 en total.
- Mostrar la traza con `GET /conversations/{id}` en Swagger (con Docker, los archivos JSONL quedan dentro del volumen): decisión → tool → propuesta → decisión humana → cierre.

## 5. Cierre (20 s)

Las tools cumplen un contrato que hoy responde un servidor MCP con datos sintéticos. Con `BACKEND=sysbrazo`, el mismo agente usa los endpoints reales de sysbrazo, con las escrituras en modo dry-run.
