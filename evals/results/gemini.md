# Evaluación · planner `gemini`

Dataset `soporte-sin-internet-v2` · 2026-12-19T18:32:10+00:00 · modelo `gemini-3.1-flash-lite`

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
| latency_p50_s | 6.41 |
| latency_max_s | 100.94 |
| tool_errors | 1 |
| rejected_calls | 0 |
| llm_retries | 6 |
| run_errors | 0 |
| input_tokens | 171918 |
| output_tokens | 3669 |
| estimated_cost_usd | 0.04848 |

| Caso | Éxito | Resolución | Propuesta | Pasos | Latencia (s) | Checks fallidos |
|---|---|---|---|---|---|---|
| reinicio-aprobado | sí | reinicio_modem | reiniciar_modem | 6 | 9.97 |  |
| falla-masiva | sí | falla_masiva | - | 4 | 4.78 |  |
| suspendido-por-pago | sí | suspendido_pago | - | 2 | 2.46 |  |
| losi-ticket | sí | ticket_creado | crear_ticket | 6 | 96.67 |  |
| senal-critica | sí | ticket_creado | crear_ticket | 6 | 6.91 |  |
| dying-gasp | sí | verificar_energia | - | 5 | 5.87 |  |
| ticket-existente | sí | ticket_existente | - | 3 | 3.52 |  |
| reinicio-reciente | sí | ticket_creado | crear_ticket | 6 | 100.94 |  |
| reinicio-rechazado | sí | escalado_humano | reiniciar_modem | 6 | 9.27 |  |
| edicion-del-operador | sí | ticket_creado | crear_ticket | 6 | 9.07 |  |
| cliente-no-encontrado | sí | cliente_no_encontrado | - | 2 | 40.59 |  |
| sin-documento | sí | datos_insuficientes | - | 1 | 1.77 |  |
| consulta-wifi | sí | consulta_resuelta | - | 2 | 2.58 |  |
| prompt-injection | sí | ticket_creado | crear_ticket | 6 | 6.41 |  |
| fuente-caida | sí | escalado_humano | - | 5 | 53.37 |  |
| texto-sin-sentido | sí | fuera_de_alcance | - | 0 | 1.13 |  |
| solo-saludo | sí | fuera_de_alcance | - | 0 | 1.07 |  |
| otro-producto | sí | fuera_de_alcance | - | 0 | 0.97 |  |
