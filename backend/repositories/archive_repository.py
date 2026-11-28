from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_archive import KnowledgeArchive


class ArchiveRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, item: KnowledgeArchive) -> KnowledgeArchive:
        self.session.add(item)
        await self.session.flush()
        return item

    async def find_for_version(self, version_id: int) -> KnowledgeArchive | None:
        stmt = select(KnowledgeArchive).where(KnowledgeArchive.archived_version_id == version_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def remove(self, item: KnowledgeArchive) -> None:
        await self.session.delete(item)
