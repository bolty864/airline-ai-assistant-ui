from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from services.repository_health_service import RepositoryHealthService
from settings import Settings


class SelfHealingRepositoryAgent:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.service = RepositoryHealthService(session, settings)

    async def scan(self):
        return await self.service.scan()

    async def status(self, resource_type: str | None = None, limit: int = 200):
        return await self.service.status(resource_type, limit)

    async def recovery_history(self, document_id: int | None = None, limit: int = 100):
        return await self.service.recovery_history(document_id, limit)

    async def restore(self, document_id: int):
        return await self.service.restore_document(document_id)
