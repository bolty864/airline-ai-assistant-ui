from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from agents.policy_drafting_agent import PolicyDraftingAgent, PolicyDraftRequestError
from database import get_session
from schemas.policy_drafting_schemas import PolicyDraftOut, PolicyDraftRequest
from services.openai_client import get_openai_client
from services.policy_drafting_service import PolicyDraftGenerationError, PolicyDraftingService
from settings import Settings, get_settings

log = logging.getLogger("aerocomply.policy_drafting")
router = APIRouter(prefix="/api/policy-drafts", tags=["Agent 5 - Policy Drafting"])


def get_policy_drafting_agent(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PolicyDraftingAgent:
    return PolicyDraftingAgent(session, settings, PolicyDraftingService(get_openai_client(), settings))


@router.post("/{document_id}", response_model=PolicyDraftOut, status_code=201)
async def generate_policy_draft(
    document_id: int,
    request: PolicyDraftRequest,
    agent: PolicyDraftingAgent = Depends(get_policy_drafting_agent),
):
    try:
        return await agent.generate(document_id, request)
    except PolicyDraftRequestError as exc:
        content = {"error": exc.code, "detail": str(exc)}
        if exc.candidates:
            content["candidate_policy_doc_codes"] = exc.candidates
        raise HTTPException(status_code=exc.status_code, detail=content) from exc
    except PolicyDraftGenerationError as exc:
        log.error("Policy draft generation failed", extra={"document_id": document_id, "error": str(exc)})
        raise HTTPException(status_code=502, detail={"error": "policy_drafting_failed", "detail": str(exc)}) from exc
