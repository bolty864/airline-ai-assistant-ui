from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models.data_discovery_finding import DataDiscoveryFinding
from models.data_discovery_scan import DataDiscoveryScan
from models.sensitive_data_inventory import SensitiveDataInventory


class DataDiscoveryRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_scan(self, sources: list[str]) -> DataDiscoveryScan:
        scan = DataDiscoveryScan(status="RUNNING", sources=sources, summary={})
        self.session.add(scan)
        await self.session.flush()
        return scan

    async def get_scan(self, scan_id: int) -> DataDiscoveryScan | None:
        return await self.session.get(DataDiscoveryScan, scan_id)

    async def add_finding(self, scan_id: int, values: dict[str, Any]) -> None:
        finding = DataDiscoveryFinding(scan_id=scan_id, **values)
        self.session.add(finding)
        inventory_values = {
            key: values[key] for key in (
                "source_type", "source", "location", "column_name", "data_type", "classification",
                "risk", "risk_score", "match_count", "confidence",
            )
        }
        statement = insert(SensitiveDataInventory).values(
            **inventory_values,
            last_scan_id=scan_id,
            first_seen_at=func.now(),
            last_seen_at=func.now(),
        )
        statement = statement.on_conflict_do_update(
            constraint="uq_sensitive_data_inventory_field",
            set_={
                "source": statement.excluded.source,
                "classification": statement.excluded.classification,
                "risk": statement.excluded.risk,
                "risk_score": statement.excluded.risk_score,
                "match_count": statement.excluded.match_count,
                "confidence": statement.excluded.confidence,
                "last_scan_id": scan_id,
                "last_seen_at": func.now(),
            },
        )
        await self.session.execute(statement)

    async def finish_scan(self, scan_id: int, status: str, summary: dict[str, Any]) -> None:
        scan = await self.get_scan(scan_id)
        if scan is not None:
            scan.status = status
            scan.summary = summary
            scan.completed_at = datetime.utcnow()

    async def reports(self, limit: int) -> list[DataDiscoveryScan]:
        result = await self.session.scalars(
            select(DataDiscoveryScan).order_by(DataDiscoveryScan.started_at.desc()).limit(limit)
        )
        return list(result)

    async def findings(
        self,
        *,
        scan_id: int | None,
        source: str | None,
        classification: str | None,
        risk: str | None,
        limit: int,
    ) -> list[DataDiscoveryFinding]:
        statement = select(DataDiscoveryFinding)
        if scan_id is not None:
            statement = statement.where(DataDiscoveryFinding.scan_id == scan_id)
        if source is not None:
            statement = statement.where(DataDiscoveryFinding.source.ilike(f"%{source}%"))
        if classification is not None:
            statement = statement.where(DataDiscoveryFinding.classification == classification)
        if risk is not None:
            statement = statement.where(DataDiscoveryFinding.risk == risk)
        result = await self.session.scalars(
            statement.order_by(DataDiscoveryFinding.created_at.desc(), DataDiscoveryFinding.id.desc()).limit(limit)
        )
        return list(result)

    async def dashboard(self) -> dict[str, Any]:
        classifications = await self.session.execute(
            select(SensitiveDataInventory.classification, func.count())
            .group_by(SensitiveDataInventory.classification)
        )
        risks = await self.session.execute(
            select(SensitiveDataInventory.risk, func.count()).group_by(SensitiveDataInventory.risk)
        )
        total = await self.session.scalar(select(func.count()).select_from(SensitiveDataInventory))
        latest = await self.session.scalar(
            select(DataDiscoveryScan).order_by(DataDiscoveryScan.started_at.desc()).limit(1)
        )
        return {
            "total_fields": total or 0,
            "by_classification": {key: count for key, count in classifications},
            "by_risk": {key: count for key, count in risks},
            "latest_scan": latest,
        }
