from __future__ import annotations

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from models import ComplianceGapAssessment, ComplianceObligation

ADVISORY_NAMESPACE = 4   # pg_advisory_xact_lock(4, document_id): serialises writers per document, across processes


class GapRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def fingerprints(self, obligation_ids: list[int]) -> dict[int, str]:
        if not obligation_ids:
            return {}
        rows = await self.session.execute(
            select(ComplianceGapAssessment.obligation_id, ComplianceGapAssessment.input_fingerprint)
            .where(ComplianceGapAssessment.obligation_id.in_(obligation_ids))
        )
        return {oid: fp for oid, fp in rows.all() if fp}

    async def lock_document(self, document_id: int) -> None:
        """Held until commit/rollback, so two runs for one document cannot interleave their writes."""
        await self.session.execute(text("SELECT pg_advisory_xact_lock(:ns, :k)"),
                                   {"ns": ADVISORY_NAMESPACE, "k": document_id})

    async def upsert_many(self, rows: list[dict]) -> None:
        if not rows:
            return
        stmt = insert(ComplianceGapAssessment).values(rows)
        update = {c: stmt.excluded[c] for c in rows[0] if c != "obligation_id"}
        update["updated_at"] = func.now()
        await self.session.execute(
            stmt.on_conflict_do_update(index_elements=[ComplianceGapAssessment.obligation_id], set_=update)
        )

    async def list_for_document(
        self, document_id: int, risk_rating: str | None = None, gap_type: str | None = None
    ) -> list[tuple[ComplianceGapAssessment, ComplianceObligation]]:
        stmt = (
            select(ComplianceGapAssessment, ComplianceObligation)
            .join(ComplianceObligation, ComplianceObligation.id == ComplianceGapAssessment.obligation_id)
            .options(defer(ComplianceObligation.embedding))
            .where(ComplianceObligation.document_id == document_id)
            .order_by(ComplianceGapAssessment.risk_score.desc().nullslast(), ComplianceObligation.id)
        )
        if risk_rating:
            stmt = stmt.where(ComplianceGapAssessment.risk_rating == risk_rating.upper())
        if gap_type:
            stmt = stmt.where(ComplianceGapAssessment.gap_type == gap_type)
        return [(g, o) for g, o in (await self.session.execute(stmt)).all()]

    async def summaries(self, obligation_ids: list[int]) -> dict[int, dict]:
        """Agent 5 context: the current gap assessment of each obligation."""
        if not obligation_ids:
            return {}
        rows = await self.session.execute(
            select(ComplianceGapAssessment.obligation_id, ComplianceGapAssessment.gap_type,
                   ComplianceGapAssessment.risk_rating, ComplianceGapAssessment.coverage_score)
            .where(ComplianceGapAssessment.obligation_id.in_(obligation_ids)))
        return {oid: {"gap_type": gt, "risk_rating": rr, "coverage_score": float(cs)} for oid, gt, rr, cs in rows.all()}
