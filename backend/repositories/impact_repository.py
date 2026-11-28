from __future__ import annotations

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import ObligationVersion, RegulationChangeImpact, RegulationImpactRun

ADVISORY_NAMESPACE = 5   # pg_advisory_xact_lock(5, document_id): one Agent 5 writer per document


class ImpactRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def lock_document(self, document_id: int) -> None:
        await self.session.execute(text("SELECT pg_advisory_xact_lock(:ns, :k)"),
                                   {"ns": ADVISORY_NAMESPACE, "k": document_id})

    # ------------------------------------------------------------------ previous version
    async def load_previous_version(self, document_id: int) -> tuple[list[ObligationVersion], str | None, str | None]:
        """(obligations of the newest snapshot, version tag of that previous version if known, tag that replaced it)."""
        newest = (await self.session.execute(
            select(func.max(ObligationVersion.generation)).where(ObligationVersion.document_id == document_id))).scalar()
        if newest is None:
            return [], None, None
        rows = (await self.session.execute(
            select(ObligationVersion).where(ObligationVersion.document_id == document_id,
                                            ObligationVersion.generation == newest)
            .order_by(ObligationVersion.id))).scalars().all()
        previous_tag = (await self.session.execute(
            select(ObligationVersion.superseded_by_version).where(
                ObligationVersion.document_id == document_id, ObligationVersion.generation == newest - 1).limit(1))).scalar()
        replaced_by = rows[0].superseded_by_version if rows else None
        return list(rows), previous_tag, replaced_by

    # ------------------------------------------------------------------ impacts
    async def fingerprints(self, document_id: int) -> dict[str, str]:
        rows = await self.session.execute(
            select(RegulationChangeImpact.impact_key, RegulationChangeImpact.fingerprint)
            .where(RegulationChangeImpact.document_id == document_id))
        return {k: fp for k, fp in rows.all() if fp}

    async def upsert_impacts(self, rows: list[dict]) -> dict[str, int]:
        """Insert or update by (document_id, impact_key); returns impact_key -> id."""
        if not rows:
            return {}
        stmt = insert(RegulationChangeImpact).values(rows)
        update = {c: stmt.excluded[c] for c in rows[0] if c not in ("document_id", "impact_key")}
        update["updated_at"] = func.now()
        stmt = stmt.on_conflict_do_update(
            index_elements=[RegulationChangeImpact.document_id, RegulationChangeImpact.impact_key], set_=update,
        ).returning(RegulationChangeImpact.impact_key, RegulationChangeImpact.id)
        return {k: i for k, i in (await self.session.execute(stmt)).all()}

    async def delete_missing(self, document_id: int, keep_keys: set[str]) -> int:
        """Impacts of changes that no longer exist in the comparison (their tasks go with them)."""
        stmt = delete(RegulationChangeImpact).where(RegulationChangeImpact.document_id == document_id)
        if keep_keys:
            stmt = stmt.where(RegulationChangeImpact.impact_key.notin_(keep_keys))
        return (await self.session.execute(stmt)).rowcount or 0

    async def list_for_document(self, document_id: int, risk_rating: str | None = None,
                                change_type: str | None = None) -> list[RegulationChangeImpact]:
        stmt = (select(RegulationChangeImpact).where(RegulationChangeImpact.document_id == document_id)
                .order_by(RegulationChangeImpact.risk_score.desc().nullslast(), RegulationChangeImpact.id))
        if risk_rating:
            stmt = stmt.where(RegulationChangeImpact.risk_rating == risk_rating.upper())
        if change_type:
            stmt = stmt.where(RegulationChangeImpact.change_type == change_type.upper())
        return list((await self.session.execute(stmt)).scalars().all())

    # ------------------------------------------------------------------ run summary
    async def get_run(self, document_id: int) -> RegulationImpactRun | None:
        return (await self.session.execute(
            select(RegulationImpactRun).where(RegulationImpactRun.document_id == document_id))).scalar_one_or_none()

    async def upsert_run(self, values: dict) -> None:
        stmt = insert(RegulationImpactRun).values(values)
        update = {c: stmt.excluded[c] for c in values if c != "document_id"}
        update["updated_at"] = func.now()
        await self.session.execute(stmt.on_conflict_do_update(
            index_elements=[RegulationImpactRun.document_id], set_=update))

    async def relink(self, document_id: int, obligation_by_key: dict[str, int | None]) -> None:
        """Unchanged impacts keep their analysis, but re-extraction gives the new clause a new obligation id."""
        for key, obligation_id in obligation_by_key.items():
            await self.session.execute(
                text("UPDATE regulation_change_impacts SET new_obligation_id = :o WHERE document_id = :d AND impact_key = :k"),
                {"o": obligation_id, "d": document_id, "k": key})
