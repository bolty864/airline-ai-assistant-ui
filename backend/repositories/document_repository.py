from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import ComplianceObligation, RegulatoryDocument


class DocumentRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, document_id: int) -> RegulatoryDocument | None:
        return await self.session.get(RegulatoryDocument, document_id)

    async def get_by_doc_code(self, doc_code: str) -> RegulatoryDocument | None:
        result = await self.session.execute(select(RegulatoryDocument).where(RegulatoryDocument.doc_code == doc_code))
        return result.scalar_one_or_none()

    async def create(self, **fields) -> RegulatoryDocument:
        doc = RegulatoryDocument(**fields)
        self.session.add(doc)
        await self.session.flush()
        return doc

    async def delete(self, doc: RegulatoryDocument) -> None:
        await self.session.delete(doc)
        await self.session.flush()

    async def list_with_counts(self, regulator: str | None = None, status: str | None = None) -> list[dict]:
        count = (
            select(func.count(ComplianceObligation.id))
            .where(ComplianceObligation.document_id == RegulatoryDocument.id)
            .correlate(RegulatoryDocument)
            .scalar_subquery()
        )
        stmt = select(RegulatoryDocument, count.label("obligation_count"))
        if regulator:
            stmt = stmt.where(RegulatoryDocument.regulator == regulator.upper())
        if status:
            stmt = stmt.where(RegulatoryDocument.status == status.upper())
        stmt = stmt.order_by(RegulatoryDocument.updated_at.desc().nullslast(), RegulatoryDocument.id.desc())
        return [{"doc": d, "obligation_count": n} for d, n in (await self.session.execute(stmt)).all()]

    async def list_for_watchdog(self, heal_retry_seconds: int, stale_healing_seconds: int) -> Sequence[RegulatoryDocument]:
        """ACTIVE docs, plus failed heals (MISSING) and stuck heals (HEALING) once their back-off has passed."""
        now = func.now()  # database clock, not the app server's (avoids timezone drift)
        stmt = select(RegulatoryDocument).where(or_(
            RegulatoryDocument.status == "ACTIVE",
            (RegulatoryDocument.status == "MISSING")
            & (RegulatoryDocument.last_verified_at < now - timedelta(seconds=heal_retry_seconds)),
            (RegulatoryDocument.status == "HEALING")
            & (RegulatoryDocument.last_verified_at < now - timedelta(seconds=stale_healing_seconds)),
        )).order_by(RegulatoryDocument.id)
        return (await self.session.execute(stmt)).scalars().all()

    async def touch_verified(self, ids: list[int]) -> None:
        if ids:
            await self.session.execute(
                update(RegulatoryDocument).where(RegulatoryDocument.id.in_(ids)).values(last_verified_at=func.now())
            )
