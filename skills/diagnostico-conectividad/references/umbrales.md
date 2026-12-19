# Umbrales y estados del módem (ONU)

Valores de laboratorio para la demo. En sysbrazo, el estado `ok` / `warning` / `critical` de cada potencia lo calcula `ClientOnuStatusService` con los umbrales que devuelve Krill para cada equipo.

## Potencia óptica de recepción (rx, dBm)

| Rango | Estado | Interpretación |
|---|---|---|
| -8 a -25 dBm | `ok` | Señal normal |
| -25 a -27 dBm | `warning` | Señal baja, todavía navegable |
| menor a -27 dBm | `critical` | Fibra dañada, conector sucio o empalme defectuoso: requiere técnico |

## Estados de registro

| Estado | Qué significa | Qué hacer |
|---|---|---|
| `online` | La ONU está registrada en la OLT | Si no navega, el problema está en el equipo o la configuración: reiniciar |
| `los` | Loss of signal: no llega luz a la ONU | Corte o daño de la fibra: ticket de alta prioridad |
| `dying_gasp` | La ONU avisó que se quedó sin energía | Pedir al cliente que revise el enchufe y el corte de luz |
| `offline` | Sin registro y sin alarma específica | Ticket para diagnóstico |
| `not_provisioned` | El equipo no está dado de alta en Krill | Ticket para diagnóstico |
