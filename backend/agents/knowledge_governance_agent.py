from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_archive import KnowledgeArchive
from models.knowledge_version import KnowledgeVersion
from repositories.archive_repository import ArchiveRepository
from repositories.publication_repository import PublicationRepository
from repositories.version_repository import VersionRepository
from services.archive_service import ArchiveService
from services.effective_date_service import EffectiveDateService
from services.effective_date_service import EffectiveDateService
from services.governance_exceptions import GovernanceConflictError, GovernanceNotFoundError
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
        self.versions = VersionService(session, versions)
        self.publication = PublicationService(session, versions, history, settings)
        self.archive = ArchiveService(session, versions, archives, history, settings)
        self.search = SearchService(session, settings)

    async def create_version(self, **kwargs) -> KnowledgeVersion:
        try:
            version = await self.versions.create(**kwargs)
            if self.settings.azure_openai_endpoint and self.settings.azure_openai_key and version.search_text:
                try:
                    from repositories.embedding_cache_repository import EmbeddingCacheRepository
                    from services.embedding_service import EmbeddingService
                    from services.openai_client import get_openai_client
                    embedder = EmbeddingService(
                        get_openai_client(),
                        self.settings.azure_openai_embedding_deployment,
                        EmbeddingCacheRepository(self.session),
                    )
                    version.embedding = (await embedder.embed_many([version.search_text]))[0]
                except Exception:
                    log.warning("knowledge version embedding failed", exc_info=True)
            await self.session.commit()
            return version
        except Exception:
            await self.session.rollback()
            raise

    async def publish(self, version_id: int, published_by: str, remarks: str | None):
        try:
            version, action = await self.publication.publish(version_id, published_by, remarks)
            await self.session.commit()
            return version, action
        except Exception:
            await self.session.rollback()
            raise

    async def archive(self, version_id: int, reason: str, archived_by: str) -> KnowledgeArchive:
        try:
            item = await self.archive.archive(version_id, reason, archived_by)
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
                    from models.publication_history import PublicationHistory
                    await self.publication.history.add(PublicationHistory(
                        entity_type=entity_type, entity_id=entity_id, version_id=published.id,
                        action_type="SUPERSEDED", action_by=rolled_back_by,
                        remarks=f"Superseded by rollback to {target.version_number}",
                    ))

            target.version_status = "PUBLISHED"
            target.published_by = rolled_back_by
            target.published_at = now
            await self.publication.embeddings.publish_version(target)
            await self.publication.embeddings.unpublish_entity_except(entity_type, entity_id, target.id)
            archive = await self.archive.archives.find_for_version(target.id)
            if archive:
                await self.archive.archives.remove(archive)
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
        return await self.search.search(query, entity_type, limit)


async def knowledge_governance_loop() -> None:
    from database import get_sessionmaker
    from settings import get_settings

    settings = get_settings()
    while True:
        try:
            async with get_sessionmaker()() as session:
                agent = KnowledgeGovernanceAgent(session, settings)
                await agent.publication.publish_due()
                await agent.archive.archive_eligible()
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("knowledge governance scheduled maintenance failed")
        with contextlib.suppress(Exception):
            await asyncio.sleep(settings.governance_scheduler_seconds)
