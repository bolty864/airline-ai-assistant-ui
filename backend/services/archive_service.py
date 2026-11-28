from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_archive import KnowledgeArchive
from models.publication_history import PublicationHistory
from repositories.archive_repository import ArchiveRepository
from repositories.publication_repository import PublicationRepository
from repositories.version_repository import VersionRepository
from services.governance_exceptions import GovernanceConflictError, GovernanceNotFoundError
from settings import Settings


class ArchiveService:
    def __init__(self, session: AsyncSession, versions: VersionRepository, archives: ArchiveRepository,
                 history: PublicationRepository, settings: Settings):
        self.session = session
        self.versions = versions
        self.archives = archives
        self.history = history
        self.settings = settings

    async def archive(self, version_id: int, reason: str, archived_by: str) -> KnowledgeArchive:
        version = await self.versions.get(version_id)
        if not version:
            raise GovernanceNotFoundError("Knowledge version not found")
        if version.version_status not in {"SUPERSEDED", "ARCHIVED"}:
            raise GovernanceConflictError("Only superseded or already obsolete versions can be archived")
        existing = await self.archives.find_for_version(version_id)
        if existing:
            return existing
        version.version_status = "ARCHIVED"
        item = KnowledgeArchive(
            entity_type=version.entity_type, entity_id=version.entity_id,
            archived_version_id=version.id, archive_reason=reason,
        )
        await self.archives.add(item)
        await self.history.add(PublicationHistory(
            entity_type=version.entity_type, entity_id=version.entity_id, version_id=version.id,
            action_type="ARCHIVED", action_by=archived_by, remarks=reason,
        ))
        await self.session.flush()
        return item

    async def archive_eligible(self) -> list:
        cutoff = datetime.utcnow() - timedelta(days=self.settings.governance_archive_days)
        archived = []
        for version in await self.versions.get_superseded_before(cutoff):
            archived.append(await self.archive(version.id,
                                               f"Automatically archived after {self.settings.governance_archive_days} days",
                                               "SYSTEM"))
        return archived
