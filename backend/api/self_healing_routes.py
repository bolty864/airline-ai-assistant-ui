from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from agents.self_healing_repository_agent import SelfHealingRepositoryAgent
from database import get_session
from schemas.self_healing_schemas import (
    RecoveryActionOut, RepositoryHealthOut, RepositoryScanOut, RepositoryStatusOut, RestoreResultOut,
)
from settings import Settings, get_settings

router = APIRouter(prefix="/api/self-healing", tags=["Agent 10 - Self-Healing Repository"])


def get_self_healing_agent(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> SelfHealingRepositoryAgent:
    return SelfHealingRepositoryAgent(session, settings)


@router.post("/scan", response_model=RepositoryScanOut)
async def scan_repository(agent: SelfHealingRepositoryAgent = Depends(get_self_healing_agent)):
    return await agent.scan()


@router.get("/status", response_model=RepositoryStatusOut)
async def repository_status(
    resource_type: str | None = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    agent: SelfHealingRepositoryAgent = Depends(get_self_healing_agent),
):
    resources = await agent.status(resource_type, limit)
    return {
        "total": len(resources),
        "healthy": sum(row.recovery_status == "HEALTHY" for row in resources),
        "issues": sum(row.recovery_status not in {"HEALTHY", "RECOVERED"} for row in resources),
        "failed": sum(row.recovery_status in {"FAILED", "NOT_RECOVERABLE"} for row in resources),
        "resources": [RepositoryHealthOut.model_validate(row) for row in resources],
    }


@router.get("/recovery-history", response_model=list[RecoveryActionOut])
async def recovery_history(
    document_id: int | None = Query(None, gt=0),
    limit: int = Query(100, ge=1, le=1000),
    agent: SelfHealingRepositoryAgent = Depends(get_self_healing_agent),
):
    actions = await agent.recovery_history(document_id, limit)
    return [RecoveryActionOut.model_validate(action) for action in actions]


@router.post("/restore/{document_id}", response_model=RestoreResultOut)
async def restore_document(
    document_id: int,
    agent: SelfHealingRepositoryAgent = Depends(get_self_healing_agent),
):
    return await agent.restore(document_id)
