from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from models.publication_history import PublicationHistory
from repositories.embedding_repository import EmbeddingRepository
from repositories.publication_repository import PublicationRepository
from repositories.version_repository import VersionRepository
from services.effective_date_service import EffectiveDateService
from services.governance_exceptions import (GovernanceConflictError, GovernanceNotFoundError,
                                            GovernanceValidationError, NotApprovedError)
from settings import Settings


class PublicationService:
    def __init__(self, session: AsyncSession, versions: VersionRepository, history: PublicationRepository,
                 settings: Settings):
        self.session = session
        self.versions = versions
        self.history = history
        self.settings = settings
        self.embeddings = EmbeddingRepository(session)

    async def verify_agent6_approval(self, version) -> None:
        if not version.approved_review_id:
            raise NotApprovedError("A Knowledge Base version requires an Agent 6 approval")
        row = await self.session.execute(
            text("SELECT review_status FROM review_requests WHERE id = :id"),
            {"id": version.approved_review_id},
        )
        status = row.scalar_one_or_none()
        if status not in {"APPROVED", "PUBLISHED"}:
            raise NotApprovedError("The Agent 6 review is not approved or published")

    async def publish(self, version_id: int, published_by: str, remarks: str | None) -> tuple:
        version = await self.versions.get(version_id)
        if not version:
            raise GovernanceNotFoundError("Knowledge version not found")
        if version.version_status not in {"DRAFT", "REVIEW", "APPROVED"}:
            raise GovernanceConflictError(f"Cannot publish version in {version.version_status} status")
        await self.verify_agent6_approval(version)
        EffectiveDateService.validate(version.effective_date, version.expiry_date)

        if not EffectiveDateService.is_effective(version.effective_date):
            version.version_status = "APPROVED"
            action = "SCHEDULED"
        else:
            version.version_status = "PUBLISHED"
            version.published_by = published_by
            version.published_at = datetime.utcnow()
            action = "PUBLISHED"
            await self.embeddings.publish_version(version)
            for previous in await self.versions.get_published(version.entity_type, version.entity_id):
                if previous.id != version.id:
                    previous.version_status = "SUPERSEDED"
                    await self.embeddings.unpublish_entity_except(
                        previous.entity_type, previous.entity_id, version.id
                    )
                    await self.history.add(PublicationHistory(
                        entity_type=previous.entity_type, entity_id=previous.entity_id, version_id=previous.id,
                        action_type="SUPERSEDED", action_by=published_by,
                        remarks=f"Superseded by version {version.version_number}",
                    ))
        await self.history.add(PublicationHistory(
            entity_type=version.entity_type, entity_id=version.entity_id, version_id=version.id,
            action_type=action, action_by=published_by, remarks=remarks,
        ))
        await self.session.flush()
        return version, action

    async def publish_due(self) -> list:
        published = []
        for version in await self.versions.get_due_scheduled(date.today()):
            record, action = await self.publish(version.id, "SYSTEM", "Automatic effective-date publication")
            published.append(record)
        return published
