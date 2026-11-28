from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.publication_history import PublicationHistory


class PublicationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, history: PublicationHistory) -> PublicationHistory:
        self.session.add(history)
        await self.session.flush()
        return history

    async def history(self, entity_type: str | None, entity_id: int) -> Sequence[PublicationHistory]:
        stmt = select(PublicationHistory).where(PublicationHistory.entity_id == entity_id)
        if entity_type:
            stmt = stmt.where(PublicationHistory.entity_type == entity_type)
        return (await self.session.execute(
            stmt.order_by(PublicationHistory.created_at.desc(), PublicationHistory.id.desc())
        )).scalars().all()
