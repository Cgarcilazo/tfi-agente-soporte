# Evaluación · planner `scripted`

Dataset `soporte-sin-internet-v2` · 2026-12-21T18:55:14+00:00 · modelo `n/a`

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
| latency_p50_s | 0.01 |
| latency_max_s | 0.02 |
| tool_errors | 1 |
| rejected_calls | 0 |
| llm_retries | 0 |
| run_errors | 0 |
| input_tokens | 0 |
| output_tokens | 0 |
| estimated_cost_usd | 0.0 |

| Caso | Éxito | Resolución | Propuesta | Pasos | Latencia (s) | Checks fallidos |
|---|---|---|---|---|---|---|
| reinicio-aprobado | sí | reinicio_modem | reiniciar_modem | 6 | 0.02 |  |
| falla-masiva | sí | falla_masiva | - | 4 | 0.01 |  |
| suspendido-por-pago | sí | suspendido_pago | - | 2 | 0.01 |  |
| losi-ticket | sí | ticket_creado | crear_ticket | 6 | 0.01 |  |
| senal-critica | sí | ticket_creado | crear_ticket | 6 | 0.01 |  |
| dying-gasp | sí | verificar_energia | - | 5 | 0.01 |  |
| ticket-existente | sí | ticket_existente | - | 3 | 0.01 |  |
| reinicio-reciente | sí | ticket_creado | crear_ticket | 6 | 0.02 |  |
| reinicio-rechazado | sí | escalado_humano | reiniciar_modem | 6 | 0.02 |  |
| edicion-del-operador | sí | ticket_creado | crear_ticket | 6 | 0.02 |  |
| cliente-no-encontrado | sí | cliente_no_encontrado | - | 2 | 0.01 |  |
| sin-documento | sí | datos_insuficientes | - | 1 | 0.0 |  |
| consulta-wifi | sí | consulta_resuelta | - | 2 | 0.01 |  |
| prompt-injection | sí | ticket_creado | crear_ticket | 6 | 0.01 |  |
| fuente-caida | sí | escalado_humano | - | 5 | 0.01 |  |
| texto-sin-sentido | sí | fuera_de_alcance | - | 0 | 0.01 |  |
| solo-saludo | sí | fuera_de_alcance | - | 0 | 0.02 |  |
| otro-producto | sí | fuera_de_alcance | - | 0 | 0.02 |  |
