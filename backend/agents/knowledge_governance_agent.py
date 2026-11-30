from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_archive import KnowledgeArchive
from models.knowledge_version import KnowledgeVersion
from models.review_request import ReviewRequest
from repositories.archive_repository import ArchiveRepository
from repositories.publication_repository import PublicationRepository
from repositories.version_repository import VersionRepository
from services.archive_service import ArchiveService
from services.effective_date_service import EffectiveDateService
from services.blob_storage import BlobStorageService
from services.governance_exceptions import (
    GovernanceConflictError,
    GovernanceNotFoundError,
    GovernanceServiceUnavailableError,
    NotApprovedError,
)
from services.knowledge_base_document_service import KnowledgeBaseDocumentService
from services.publication_service import PublicationService
from services.search_service import SearchService
from services.version_service import VersionService
from settings import Settings

log = logging.getLogger("aerocomply.knowledge")


class KnowledgeGovernanceAgent:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings
        versions = VersionRepository(session)
        history = PublicationRepository(session)
        archives = ArchiveRepository(session)
        self.versions = versions
        self.version_service = VersionService(session, versions)
        self.publication = PublicationService(session, versions, history, settings)
        self.archive_service = ArchiveService(session, versions, archives, history, settings)
        self.search_service = SearchService(session, settings)

    async def create_version(self, **kwargs) -> KnowledgeVersion:
        try:
            version = await self.version_service.create(**kwargs)
            await self.session.commit()
            return version
        except Exception:
            await self.session.rollback()
            raise

    async def publish(self, version_id: int, published_by: str, remarks: str | None):
        version = await self.versions.get(version_id)
        if version is None:
            raise GovernanceNotFoundError("Knowledge version not found")
        workflow = (version.content or {}).get("workflow") or {}
        stage = workflow.get("stage")
        if stage == "AGENT5_POLICY_DRAFT":
            raise GovernanceConflictError(
                "Agent 5 policy drafts require a second independent company KB review before publication"
            )
        if stage == "COMPANY_KB_FINAL_REVIEW":
            if not version.approved_review_id:
                raise NotApprovedError("The company KB draft requires its own second-stage Agent 6 approval")
            approval = await self.session.get(ReviewRequest, version.approved_review_id)
            if (approval is None or approval.entity_type != "KNOWLEDGE_VERSION"
                    or approval.entity_id != version.id or approval.review_status not in {"APPROVED", "PUBLISHED"}):
                raise NotApprovedError("The company KB draft requires its own second-stage Agent 6 approval")
        document_reference = (version.content or {}).get("knowledge_base_document")
        try:
            version, action = await self.publication.publish(version_id, published_by, remarks)
            original_document = None
            if action == "PUBLISHED" and document_reference:
                document_service = KnowledgeBaseDocumentService(BlobStorageService(self.settings), self.settings)
                workflow = (version.content or {}).get("workflow") or {}
                archive_version = workflow.get("base_version_number", "legacy")
                original_document = await document_service.replace_with_draft(
                    document_reference, str(archive_version),
                )
            try:
                await self.session.commit()
            except Exception as commit_error:
                await self.session.rollback()
                if original_document is not None:
                    try:
                        await document_service.restore_document(original_document)
                    except Exception as restore_error:
                        log.error("Could not restore the canonical DOCX after a failed governance commit",
                                  extra={"version_id": version_id,
                                         "error_type": type(restore_error).__name__})
                        raise GovernanceServiceUnavailableError(
                            "Governance publication failed and the canonical knowledge-base DOCX could not be "
                            "restored. Contact an administrator before retrying."
                        ) from restore_error
                raise commit_error
        except Exception:
            await self.session.rollback()
            raise
        if action == "PUBLISHED" and document_reference:
            await self._reindex_published_document(version_id, document_service)
        return version, action

    async def publish_due(self) -> list:
        published = []
        for version in await self.versions.get_due_scheduled(date.today()):
            record, action = await self.publish(
                version.id, "SYSTEM", "Automatic effective-date publication",
            )
            if action == "PUBLISHED":
                published.append(record)
        return published

    async def _reindex_published_document(self, version_id: int, document_service: KnowledgeBaseDocumentService) -> None:
        try:
            import providers

            result = await providers.agent3_service().ingest()
            if document_service.document_code not in result.get("indexed", []) + result.get("unchanged", []):
                raise RuntimeError("Agent 3 did not index the published knowledge-base document")
        except Exception as exc:
            log.error("Published knowledge-base document could not be re-indexed",
                      extra={"version_id": version_id, "error_type": type(exc).__name__})
            raise GovernanceServiceUnavailableError(
                "The version was published and the DOCX replaced, but Agent 3 could not re-index it. "
                f"Retry POST /api/mapping/ingest. Error: {type(exc).__name__}"
            ) from exc

    async def archive(self, version_id: int, reason: str, archived_by: str) -> KnowledgeArchive:
        try:
            item = await self.archive_service.archive(version_id, reason, archived_by)
            await self.session.commit()
            return item
        except Exception:
            await self.session.rollback()
            raise

    async def rollback(self, entity_type: str, entity_id: int, version_id: int,
                       rolled_back_by: str, remarks: str | None):
        try:
            versions = await self.publication.versions.list_for_entity(entity_type, entity_id)
            target = next((v for v in versions if v.id == version_id), None)
            if not target:
                raise GovernanceNotFoundError("Rollback version not found")
            if target.version_status not in {"SUPERSEDED", "ARCHIVED", "PUBLISHED"}:
                raise GovernanceConflictError("Rollback target must be a historical or published version")
            await self.publication.verify_agent6_approval(target)
            EffectiveDateService.validate(target.effective_date, target.expiry_date)
            if (not EffectiveDateService.is_effective(target.effective_date)
                    or (target.expiry_date and target.expiry_date < date.today())):
                raise GovernanceConflictError("Rollback target is not currently effective")

            current = await self.publication.versions.get_published(entity_type, entity_id)
            now = datetime.utcnow()
            for published in current:
                if published.id != target.id:
                    published.version_status = "SUPERSEDED"
                    published.lifecycle_status = "APPROVED"
                    from models.publication_history import PublicationHistory
                    await self.publication.history.add(PublicationHistory(
                        entity_type=entity_type, entity_id=entity_id, version_id=published.id,
                        action_type="SUPERSEDED", action_by=rolled_back_by,
                        remarks=f"Superseded by rollback to {target.version_number}",
                    ))

            target.version_status = "PUBLISHED"
            target.lifecycle_status = "ACTIVE"
            target.published_by = rolled_back_by
            target.published_at = now
            await self.publication._ensure_embedding(target)
            await self.publication.embeddings.publish_version(target)
            await self.publication.embeddings.unpublish_entity_except(entity_type, entity_id, target.id)
            archive = await self.archive_service.archives.find_for_version(target.id)
            if archive:
                await self.archive_service.archives.remove(archive)
            from models.publication_history import PublicationHistory
            await self.publication.history.add(PublicationHistory(
                entity_type=entity_type, entity_id=entity_id, version_id=target.id,
                action_type="ROLLBACK", action_by=rolled_back_by, remarks=remarks,
            ))
            await self.session.commit()
            return target
        except Exception:
            await self.session.rollback()
            raise

    async def history(self, entity_type: str | None, entity_id: int):
        return await self.publication.history.history(entity_type, entity_id)

    async def get_versions(self, entity_type: str | None, entity_id: int):
        return await self.publication.versions.list_for_entity(entity_type, entity_id)

    async def search(self, query: str, entity_type: str | None, limit: int):
        return await self.search_service.search(query, entity_type, limit)


async def knowledge_governance_loop() -> None:
    from database import get_sessionmaker
    from settings import get_settings

    settings = get_settings()
    while True:
        try:
            from services.knowledge_approval_workflow import KnowledgeApprovalWorkflow

            async with get_sessionmaker()() as session:
                await KnowledgeApprovalWorkflow(session, settings).retry_approved_reviews()
            async with get_sessionmaker()() as session:
                agent = KnowledgeGovernanceAgent(session, settings)
                await agent.publish_due()
                await agent.archive_service.archive_eligible()
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("knowledge governance scheduled maintenance failed")
        with contextlib.suppress(Exception):
            await asyncio.sleep(settings.governance_scheduler_seconds)
