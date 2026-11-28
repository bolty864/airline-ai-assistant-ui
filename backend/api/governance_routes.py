from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import JSONResponse

from agents.knowledge_governance_agent import KnowledgeGovernanceAgent
from database import get_session
from schemas.governance_schemas import (
    ArchiveRequest, GovernanceSearchOut, GovernanceVersionOut, PublicationHistoryOut,
    PublishRequest, RollbackRequest, VersionCreateRequest,
)
from settings import Settings, get_settings

router = APIRouter(prefix="/api/governance", tags=["Agent 7 - Knowledge Base Governance"])


def get_governance_agent(
    session=Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeGovernanceAgent:
    return KnowledgeGovernanceAgent(session, settings)


@router.post("/version", response_model=GovernanceVersionOut, status_code=status.HTTP_201_CREATED)
async def create_governance_version(
    body: VersionCreateRequest,
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    version = await agent.create_version(
        entity_type=body.entity_type, entity_id=body.entity_id, version=body.version,
        status=body.status, effective_date=body.effective_date, expiry_date=body.expiry_date,
        previous_version_id=body.previous_version_id, approved_review_id=body.approved_review_id,
        content=body.content, search_text=body.search_text,
    )
    return GovernanceVersionOut.model_validate(version)


@router.post("/publish", response_model=GovernanceVersionOut)
async def publish_governance_version(
    body: PublishRequest,
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    version, _ = await agent.publish(body.version_id, body.published_by, body.remarks)
    return GovernanceVersionOut.model_validate(version)


@router.post("/archive", response_model=dict)
async def archive_governance_version(
    body: ArchiveRequest,
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    item = await agent.archive(body.version_id, body.archive_reason, body.archived_by)
    return {"id": item.id, "entity_type": item.entity_type, "entity_id": item.entity_id,
            "archived_version_id": item.archived_version_id, "archive_reason": item.archive_reason,
            "archived_at": item.archived_at}


@router.post("/rollback", response_model=GovernanceVersionOut)
async def rollback_governance_version(
    body: RollbackRequest,
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    version = await agent.rollback(body.entity_type, body.entity_id, body.version_id,
                                   body.rolled_back_by, body.remarks)
    return GovernanceVersionOut.model_validate(version)


@router.get("/history/{entityId}", response_model=list[PublicationHistoryOut])
async def governance_history(
    entityId: int,
    entity_type: str | None = Query(None),
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    return [PublicationHistoryOut.model_validate(item)
            for item in await agent.history(entity_type, entityId)]


@router.get("/search", response_model=list[GovernanceSearchOut])
async def governance_search(
    q: str = Query(min_length=1),
    entity_type: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    results = await agent.search(q, entity_type, limit)
    return [GovernanceSearchOut(version=GovernanceVersionOut.model_validate(row["version"]),
                                score=row["score"]) for row in results]


@router.get("/version/{entityId}", response_model=list[GovernanceVersionOut])
async def governance_versions(
    entityId: int,
    entity_type: str | None = Query(None),
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
):
    return [GovernanceVersionOut.model_validate(item)
            for item in await agent.get_versions(entity_type, entityId)]

