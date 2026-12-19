# Arquitectura

## Componentes

```mermaid
flowchart LR
    subgraph UI["Interfaz"]
        C["Streamlit · Cliente<br/>reclamo + documento"]
        O["Streamlit · Operador<br/>aprobar / modificar / rechazar"]
    end
    API["FastAPI<br/>/conversations · /decision"]
    subgraph AG["Agente (LangGraph)"]
        I["intent_gate<br/>¿es un problema de conexión?"]
        A["agent<br/>Planner decide la próxima tool"]
        T["tools<br/>valida schema + política"]
        H["human_review<br/>interrupt()"]
        F["finalize"]
    end
    SK["Skill<br/>diagnostico-conectividad<br/>SKILL.md + references/"]
    LLM["Gemini<br/>function calling"]
    subgraph PERS["Persistencia (SQLite)"]
        CP["checkpoints.sqlite<br/>estado por thread"]
        MEM["memory.sqlite<br/>casos previos + auditoría HITL"]
        TR["traces/*.jsonl"]
    end
    subgraph BE["Backend de soporte (BACKEND=)"]
        MOCK["mock<br/>en proceso"]
        MCP["mcp<br/>servidor MCP sysbrazo-mock"]
        SYS["sysbrazo<br/>API real (bot + Krill)"]
    end

    C --> API
    O --> API
    API --> I
    I -->|sin_servicio / consulta_soporte| A
    I -->|fuera_de_alcance| F
    A <--> LLM
    SK -. instrucciones y tools permitidas .-> A
    A --> T
    T -->|lectura| BE
    T -->|observación| A
    T -->|reiniciar_modem / crear_ticket| H
    H -->|aprobado| BE
    H --> A
    A --> F
    AG --- CP
    T --- MEM
    F --- MEM
    API --- TR
```

## Flujo principal

```mermaid
sequenceDiagram
    actor Cliente
    participant API
    participant Agente as Agente (Gemini)
    participant Tools
    participant Backend as sysbrazo (mock / MCP / API)
    actor Operador

    Cliente->>API: "No tengo internet" + documento
    API->>Agente: start(thread_id)
    Agente->>Agente: intent_gate: sin_servicio (si no, termina con fuera_de_alcance)
    Agente->>Tools: buscar_cliente(document_id)
    Tools->>Backend: get_client
    Agente->>Tools: consultar_tickets_abiertos / consultar_falla_masiva
    Agente->>Tools: consultar_estado_modem
    Tools->>Backend: estado ONU (Krill)
    Agente->>Tools: reiniciar_modem(client_id, motivo)
    Tools-->>API: pausa (interrupt) · waiting_approval
    Operador->>API: approve / edit / reject (action_id)
    API->>Agente: Command(resume=decision)
    Agente->>Backend: restart_modem (solo si se aprobó)
    Agente->>API: finalizar(resolucion, mensaje)
    API-->>Cliente: respuesta final
```

## Piezas y responsabilidades

| Pieza | Archivo | Responsabilidad |
|---|---|---|
| Intención | `src/soporte_agent/intent.py` | Clasifica el mensaje antes del agente (Gemini con structured output o reglas offline); lo fuera de alcance termina sin tocar tools |
| Planner | `src/soporte_agent/planners.py` | `GeminiPlanner` elige la próxima tool con function calling (`mode=ANY`); `ScriptedPlanner` es la misma skill escrita como código, para tests y CI |
| Grafo | `src/soporte_agent/agent.py` | Nodos `intent_gate`, `agent`, `tools`, `human_review`, `finalize`; presupuesto de pasos; traza por evento |
| Tools | `src/soporte_agent/tools.py` | 7 tools + `finalizar`, schemas Pydantic, separación lectura / efecto, política "solo el cliente identificado" |
| Skill | `skills/diagnostico-conectividad/` | Procedimiento, tabla de decisión, umbrales y base de conocimiento; declara qué tools puede usar el agente |
| Estado | LangGraph + `SqliteSaver` | Estado de cada conversación; permite retomar después de la aprobación, incluso tras reiniciar la API |
| Memoria | `src/soporte_agent/memory.py` | Casos previos por cliente (los ve `buscar_cliente`) y auditoría de cada decisión humana |
| Backends | `src/soporte_agent/backends/` | `mock`, `mcp` y `sysbrazo` cumplen el mismo contrato `SupportBackend` |
| Servidor MCP | `src/soporte_agent/mock_server/server.py` | Publica las operaciones de soporte como tools MCP sobre datos sintéticos |
| API | `src/soporte_agent/api.py` | `POST /conversations`, `GET /conversations/{id}`, `POST /conversations/{id}/decision`, `GET /approvals` (bandeja del operador con filtros por tipo, prioridad, categoría y documento) |
| UI | `ui/streamlit_app.py`, `ui/validation.py` | Vista del cliente y bandeja del operador, con contadores, filtros y validación de formularios antes de llamar a la API |
| Evaluación | `evals/` | Dataset de 18 casos, runner y resultados |

## Correspondencia con sysbrazo

| Agente | sysbrazo |
|---|---|
| `buscar_cliente` | `GET /api/botmaker/client/by-document` |
| `consultar_falla_masiva` | `GET /api/botmaker/client/check-incidents` (alarmas de Krill, tickets masivos e incidentes manuales) |
| `consultar_estado_modem` | Ruta interna de estado de la ONU vía Krill (`ClientOnuStatusService`), configurada con `SYSBRAZO_ONU_STATUS_PATH`; no se publica en el repositorio |
| `consultar_tickets_abiertos` | `GET /api/botmaker/client/{clientId}/tickets` |
| `crear_ticket` | `POST /api/botmaker/technical_support/create-ticket` con `step.ticket_data` = `AutoDiagnosticMessageStepKey` |
| `reiniciar_modem` | `POST /api/portal/technical_support/reboot-cpe/{clientId}` (requiere sesión de portal) |
