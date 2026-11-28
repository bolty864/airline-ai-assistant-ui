from __future__ import annotations

import json

from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_version import KnowledgeVersion
from repositories.version_repository import VersionRepository
from services.effective_date_service import EffectiveDateService
from services.governance_exceptions import GovernanceConflictError, GovernanceValidationError

ENTITY_TYPES = {"REGULATION", "CLAUSE", "OBLIGATION", "CONTROL", "POLICY", "GUIDANCE"}
STATUSES = {"DRAFT", "REVIEW", "APPROVED", "PUBLISHED", "SUPERSEDED", "ARCHIVED"}


class VersionService:
    def __init__(self, session: AsyncSession, versions: VersionRepository):
        self.session = session
        self.versions = versions

    async def create(self, entity_type: str, entity_id: int, version: str, status: str,
                     effective_date, expiry_date, previous_version_id: int | None,
                     approved_review_id: int | None, content: dict, search_text: str | None) -> KnowledgeVersion:
        normalized_type = entity_type.strip().upper()
        normalized_status = status.strip().upper()
        if normalized_type not in ENTITY_TYPES:
            raise GovernanceValidationError(f"Unsupported entity_type: {entity_type}")
        if normalized_status not in {"DRAFT", "REVIEW", "APPROVED"}:
            raise GovernanceValidationError("New versions must start as DRAFT, REVIEW, or APPROVED")
        EffectiveDateService.validate(effective_date, expiry_date)
        if await self.versions.find_existing(normalized_type, entity_id, version):
            raise GovernanceConflictError("This entity version already exists")
        if previous_version_id:
            previous = await self.versions.get(previous_version_id)
            if not previous or previous.entity_type != normalized_type or previous.entity_id != entity_id:
                raise GovernanceValidationError("previous_version_id does not identify this entity")

        text = search_text or " ".join(str(value) for value in content.values()) if content else (search_text or "")
        record = KnowledgeVersion(
            entity_type=normalized_type, entity_id=entity_id, version_number=version,
            version_status=normalized_status, effective_date=effective_date, expiry_date=expiry_date,
            previous_version_id=previous_version_id, approved_review_id=approved_review_id,
            content=content, search_text=text,
        )
        await self.versions.add(record)
        return record
