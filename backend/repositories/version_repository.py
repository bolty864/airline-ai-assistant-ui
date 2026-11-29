from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_version import KnowledgeVersion


class VersionRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, version: KnowledgeVersion) -> KnowledgeVersion:
        self.session.add(version)
        await self.session.flush()
        return version

    async def get(self, version_id: int) -> KnowledgeVersion | None:
        return await self.session.get(KnowledgeVersion, version_id)

    async def find_existing(self, entity_type: str, entity_id: int, version_number: str) -> KnowledgeVersion | None:
        stmt = select(KnowledgeVersion).where(
            KnowledgeVersion.entity_type == entity_type,
            KnowledgeVersion.entity_id == entity_id,
            KnowledgeVersion.version_number == version_number,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_entity(self, entity_type: str | None, entity_id: int) -> Sequence[KnowledgeVersion]:
        stmt = select(KnowledgeVersion).where(KnowledgeVersion.entity_id == entity_id)
        if entity_type:
            stmt = stmt.where(KnowledgeVersion.entity_type == entity_type)
        stmt = stmt.order_by(KnowledgeVersion.created_at.desc(), KnowledgeVersion.id.desc())
        return (await self.session.execute(stmt)).scalars().all()

    async def get_published(self, entity_type: str, entity_id: int) -> Sequence[KnowledgeVersion]:
        stmt = (select(KnowledgeVersion)
                .where(KnowledgeVersion.entity_type == entity_type,
                       KnowledgeVersion.entity_id == entity_id,
                       KnowledgeVersion.version_status == "PUBLISHED")
                .order_by(KnowledgeVersion.published_at.desc()))
        return (await self.session.execute(stmt)).scalars().all()

    async def get_due_scheduled(self, today: date) -> Sequence[KnowledgeVersion]:
        stmt = (select(KnowledgeVersion).where(
            KnowledgeVersion.version_status == "APPROVED",
            KnowledgeVersion.effective_date.is_not(None),
            KnowledgeVersion.effective_date <= today,
            or_(KnowledgeVersion.expiry_date.is_(None), KnowledgeVersion.expiry_date >= today),
        ).order_by(KnowledgeVersion.effective_date, KnowledgeVersion.id))
        return (await self.session.execute(stmt)).scalars().all()

    async def get_superseded_before(self, cutoff: datetime) -> Sequence[KnowledgeVersion]:
        stmt = (select(KnowledgeVersion).where(
            KnowledgeVersion.version_status == "SUPERSEDED",
            KnowledgeVersion.published_at.is_not(None),
            KnowledgeVersion.published_at < cutoff,
        ).order_by(KnowledgeVersion.published_at))
        return (await self.session.execute(stmt)).scalars().all()
