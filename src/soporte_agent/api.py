"""HTTP API. Run: uvicorn soporte_agent.api:app --app-dir src --port 8010 (Swagger in /docs)."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from soporte_agent import __version__
from soporte_agent.agent import HumanDecision
from soporte_agent.service import ConversationNotFound, DecisionConflict, SupportAgentService

app = FastAPI(
    title="Agente de soporte «Sin internet»",
    version=__version__,
    description="Diagnóstico de conectividad con aprobación humana antes de reiniciar módems o abrir tickets.",
)


@lru_cache
def get_service() -> SupportAgentService:
    return SupportAgentService()


class StartRequest(BaseModel):
    message: str = Field(min_length=3, max_length=1000, examples=["No tengo internet desde ayer"])
    document_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{5,20}$", examples=["1010101010"])
    contact_phone: str | None = Field(default=None, pattern=r"^\+?\d{7,15}$",
                                      description="Teléfono de contacto; el backend sysbrazo lo exige para consultar incidentes")


@app.get("/health")
def health(service: SupportAgentService = Depends(get_service)) -> dict[str, Any]:
    return {"status": "ok", "planner": service.planner.name, "backend": service.backend.name,
            "skill": f"{service.skill.name}@{service.skill.version}"}


@app.post("/conversations", status_code=201)
def start_conversation(body: StartRequest, service: SupportAgentService = Depends(get_service)) -> dict[str, Any]:
    return service.start(body.message, body.document_id, body.contact_phone)


@app.get("/conversations")
def list_conversations(status: str | None = Query(default=None, pattern="^(running|waiting_approval|completed)$"),
                       service: SupportAgentService = Depends(get_service)) -> list[dict[str, Any]]:
    return service.memory.conversations(status=status)


@app.get("/conversations/{thread_id}")
def get_conversation(thread_id: str, service: SupportAgentService = Depends(get_service)) -> dict[str, Any]:
    try:
        return service.view(thread_id)
    except ConversationNotFound:
        raise HTTPException(status_code=404, detail="Conversación inexistente") from None


@app.post("/conversations/{thread_id}/decision")
def decide(thread_id: str, body: HumanDecision, service: SupportAgentService = Depends(get_service)) -> dict[str, Any]:
    try:
        return service.decide(thread_id, body)
    except ConversationNotFound:
        raise HTTPException(status_code=404, detail="Conversación inexistente") from None
    except DecisionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
