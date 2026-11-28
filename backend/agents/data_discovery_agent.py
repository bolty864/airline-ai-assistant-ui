from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from schemas.data_discovery_schemas import DataDiscoveryScanRequest
from services.data_discovery_service import DataDiscoveryService
from settings import Settings


class DataDiscoveryAgent:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.service = DataDiscoveryService(session, settings)

    async def scan(self, request: DataDiscoveryScanRequest):
        return await self.service.scan(request)

    async def reports(self, limit: int):
        return await self.service.reports(limit)

    async def findings(self, scan_id: int | None, source: str | None, classification: str | None,
                       risk: str | None, limit: int):
        return await self.service.findings(scan_id, source, classification, risk, limit)

    async def dashboard(self):
        return await self.service.dashboard()
