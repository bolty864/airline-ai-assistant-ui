from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.repository_health_status import RepositoryHealthStatus
from models.repository_recovery_action import RepositoryRecoveryAction


class RepositoryHealthRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_status(self, resource_key: str) -> RepositoryHealthStatus | None:
        stmt = select(RepositoryHealthStatus).where(RepositoryHealthStatus.resource_key == resource_key)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_status(self, resource_type: str | None = None, limit: int = 200):
        stmt = select(RepositoryHealthStatus)
        if resource_type:
            stmt = stmt.where(RepositoryHealthStatus.resource_type == resource_type.upper())
        stmt = stmt.order_by(RepositoryHealthStatus.checked_at.desc(), RepositoryHealthStatus.id.desc()).limit(limit)
        return (await self.session.execute(stmt)).scalars().all()

    async def upsert_status(self, **fields) -> RepositoryHealthStatus:
        record = await self.get_status(fields["resource_key"])
        if record is None:
            record = RepositoryHealthStatus(**fields)
            self.session.add(record)
        else:
            for key, value in fields.items():
                setattr(record, key, value)
        await self.session.flush()
        return record

    async def add_action(self, **fields) -> RepositoryRecoveryAction:
        action = RepositoryRecoveryAction(**fields)
        self.session.add(action)
        await self.session.flush()
        return action

    async def list_actions(self, document_id: int | None = None, limit: int = 100):
        stmt = select(RepositoryRecoveryAction)
        if document_id is not None:
            stmt = stmt.where(RepositoryRecoveryAction.document_id == document_id)
        stmt = stmt.order_by(RepositoryRecoveryAction.detected_at.desc(),
                             RepositoryRecoveryAction.id.desc()).limit(limit)
        return (await self.session.execute(stmt)).scalars().all()
