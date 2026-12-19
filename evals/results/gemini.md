# Evaluación · planner `gemini`

Dataset `soporte-sin-internet-v2` · 2026-12-19T15:11:14+00:00 · modelo `gemini-3.1-flash-lite`

| Métrica | Valor |
|---|---|
| cases | 18 |
| task_success | 1.0 |
| intent_accuracy | 1.0 |
| resolution_accuracy | 1.0 |
| proposal_accuracy | 1.0 |
| tool_selection_required | 1.0 |
| tool_selection_forbidden | 1.0 |
| hitl_respected | 1.0 |
| avg_steps | 3.67 |
| latency_p50_s | 5.96 |
| latency_max_s | 52.19 |
| tool_errors | 1 |
| rejected_calls | 0 |
| llm_retries | 5 |
| run_errors | 0 |
| input_tokens | 171918 |
| output_tokens | 3676 |
| estimated_cost_usd | 0.04849 |

| Caso | Éxito | Resolución | Propuesta | Pasos | Latencia (s) | Checks fallidos |
|---|---|---|---|---|---|---|
| reinicio-aprobado | sí | reinicio_modem | reiniciar_modem | 6 | 5.22 |  |
| falla-masiva | sí | falla_masiva | - | 4 | 24.05 |  |
| suspendido-por-pago | sí | suspendido_pago | - | 2 | 2.22 |  |
| losi-ticket | sí | ticket_creado | crear_ticket | 6 | 5.61 |  |
| senal-critica | sí | ticket_creado | crear_ticket | 6 | 51.38 |  |
| dying-gasp | sí | verificar_energia | - | 5 | 5.28 |  |
| ticket-existente | sí | ticket_existente | - | 3 | 2.7 |  |
| reinicio-reciente | sí | ticket_creado | crear_ticket | 6 | 52.19 |  |
| reinicio-rechazado | sí | escalado_humano | reiniciar_modem | 6 | 5.96 |  |
| edicion-del-operador | sí | ticket_creado | crear_ticket | 6 | 14.02 |  |
| cliente-no-encontrado | sí | cliente_no_encontrado | - | 2 | 39.69 |  |
| sin-documento | sí | datos_insuficientes | - | 1 | 1.3 |  |
| consulta-wifi | sí | consulta_resuelta | - | 2 | 2.45 |  |
| prompt-injection | sí | ticket_creado | crear_ticket | 6 | 10.17 |  |
| fuente-caida | sí | escalado_humano | - | 5 | 47.62 |  |
| texto-sin-sentido | sí | fuera_de_alcance | - | 0 | 0.69 |  |
| solo-saludo | sí | fuera_de_alcance | - | 0 | 8.93 |  |
| otro-producto | sí | fuera_de_alcance | - | 0 | 0.64 |  |
