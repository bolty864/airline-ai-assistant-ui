import io
import logging

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from api.review_dependencies import get_actor
from agents.knowledge_governance_agent import KnowledgeGovernanceAgent
from agents.knowledge_policy_import_agent import KnowledgePolicyImportAgent
from database import get_session
from schemas.governance_schemas import (
    ArchiveRequest, CompanyKnowledgeDraftUpdate, CompanyKnowledgeDraftUpdateOut, GovernanceSearchOut,
    GovernanceVersionOut, ImportablePolicyOut, ImportPolicyRequest, KnowledgeBaseDocumentOut, PolicyImportOut,
    PublicationHistoryOut, PublishRequest, RollbackRequest, VersionCreateRequest,
)
from services.knowledge_approval_workflow import KnowledgeApprovalWorkflow
from services.review_workflow import Actor
from services.blob_storage import BlobNotFoundError, BlobStorageService
from services.governance_exceptions import GovernanceError, GovernanceNotFoundError, GovernanceServiceUnavailableError
from services.knowledge_base_document_service import DOCX_CONTENT_TYPE, KnowledgeBaseDocumentService
from settings import Settings, get_settings

log = logging.getLogger("aerocomply.governance")
router = APIRouter(prefix="/api/governance", tags=["Agent 7 - Knowledge Base Governance"])


def get_governance_agent(
    session=Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeGovernanceAgent:
    return KnowledgeGovernanceAgent(session, settings)


def get_policy_import_agent(
    session=Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgePolicyImportAgent:
    return KnowledgePolicyImportAgent(session, settings)


def get_knowledge_base_document_service(
    settings: Settings = Depends(get_settings),
) -> KnowledgeBaseDocumentService:
    return KnowledgeBaseDocumentService(BlobStorageService(settings), settings)


@router.get("/knowledge-base/document", response_model=KnowledgeBaseDocumentOut)
async def get_knowledge_base_document(
    document: KnowledgeBaseDocumentService = Depends(get_knowledge_base_document_service),
):
    try:
        return await document.get_document()
    except GovernanceError:
        raise
    except BlobNotFoundError:
        raise
    except Exception as exc:
        log.error("Could not read the knowledge-base DOCX", extra={"error_type": type(exc).__name__})
        raise GovernanceServiceUnavailableError(
            f"Could not read the knowledge-base DOCX: {type(exc).__name__}"
        ) from exc


@router.get("/knowledge-base/document/download")
async def download_knowledge_base_document(
    document: KnowledgeBaseDocumentService = Depends(get_knowledge_base_document_service),
):
    try:
        data = await document.download_document()
    except BlobNotFoundError:
        raise
    except Exception as exc:
        log.error("Could not download the knowledge-base DOCX", extra={"error_type": type(exc).__name__})
        raise GovernanceServiceUnavailableError(
            f"Could not download the knowledge-base DOCX: {type(exc).__name__}"
        ) from exc
    return StreamingResponse(
        io.BytesIO(data),
        media_type=DOCX_CONTENT_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{document.filename}"'},
    )


@router.get("/knowledge-base/drafts/{version_id}/download")
async def download_knowledge_base_draft(
    version_id: int,
    agent: KnowledgeGovernanceAgent = Depends(get_governance_agent),
    document: KnowledgeBaseDocumentService = Depends(get_knowledge_base_document_service),
):
    version = await agent.versions.get(version_id)
    if version is None:
        raise GovernanceNotFoundError("Knowledge version not found")
    reference = (version.content or {}).get("knowledge_base_document")
    if not reference:
        raise GovernanceNotFoundError("This knowledge version has no staged DOCX draft")
    try:
        data = await document.download_draft(reference)
    except GovernanceError:
        raise
    except BlobNotFoundError as exc:
        raise GovernanceNotFoundError("The staged knowledge-base draft file is missing") from exc
    except Exception as exc:
        log.error("Could not download the staged knowledge-base draft",
                  extra={"version_id": version_id, "error_type": type(exc).__name__})
        raise GovernanceServiceUnavailableError(
            f"Could not download the staged knowledge-base draft: {type(exc).__name__}"
        ) from exc
    filename = reference["draft_blob_path"].rsplit("/", 1)[-1]
    return StreamingResponse(
        io.BytesIO(data),
        media_type=DOCX_CONTENT_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/policies", response_model=list[ImportablePolicyOut])
async def list_importable_policies(
    agent: KnowledgePolicyImportAgent = Depends(get_policy_import_agent),
):
    return await agent.list_policies()


@router.post("/import-policy/{doc_code}", response_model=PolicyImportOut, status_code=status.HTTP_201_CREATED)
async def import_policy_for_copilot(
    doc_code: str,
    body: ImportPolicyRequest,
    agent: KnowledgePolicyImportAgent = Depends(get_policy_import_agent),
):
    result = await agent.import_policy(doc_code, body.effective_date, body.expiry_date)
    result["version"] = GovernanceVersionOut.model_validate(result["version"])
    return PolicyImportOut(**result)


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


@router.patch("/drafts/{version_id}", response_model=CompanyKnowledgeDraftUpdateOut)
async def edit_company_knowledge_draft(
    version_id: int,
    body: CompanyKnowledgeDraftUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    result = await KnowledgeApprovalWorkflow(session, settings).edit_company_kb_draft(
        version_id, body.review_id, actor, body,
    )
    return CompanyKnowledgeDraftUpdateOut(
        version_id=version_id,
        review_id=body.review_id,
        review_status=result["review_status"],
        effective_date=result["effective_date"],
        draft_blob_path=result["draft_blob_path"],
    )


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

