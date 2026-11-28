from __future__ import annotations

import logging
from collections.abc import Sequence

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from models import ComplianceObligation

log = logging.getLogger(__name__)

_SNAPSHOT_SQL = text("""
    INSERT INTO regulation_obligation_versions
        (document_id, generation, clause_ref, obligation_text, obligation_type, owner_function, severity, target_system,
         citation, confidence_score, embedding, mapped_assets, superseded_by_hash, superseded_by_version)
    SELECT o.document_id, :generation, o.clause_ref, o.obligation_text, o.obligation_type, o.owner_function, o.severity,
           o.target_system, o.citation, o.confidence_score, o.embedding,
           COALESCE((
               SELECT jsonb_agg(jsonb_build_object(
                          'type', m.target_type, 'code', m.target_code, 'link_type', m.link_type,
                          'relevance', m.relevance_score, 'name', COALESCE(c.name, s.name, ec.heading, m.target_code),
                          'owner', COALESCE(c.owner_function, s.owner_function)))
               FROM obligation_mappings m
               LEFT JOIN controls c ON m.target_type = 'CONTROL' AND c.id = m.target_id
               LEFT JOIN systems s ON m.target_type = 'SYSTEM' AND s.id = m.target_id
               LEFT JOIN enterprise_chunks ec ON m.target_type = 'POLICY_SECTION' AND ec.id = m.target_id
               WHERE m.obligation_id = o.id AND COALESCE(m.review_status, 'PROPOSED') <> 'REJECTED'
                 AND m.link_type <> 'CONTEXTUAL'), '[]'::jsonb),
           :hash, :version
    FROM compliance_obligations o WHERE o.document_id = :doc ORDER BY o.id
""")


class ObligationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_by_document(self, document_id: int) -> Sequence[ComplianceObligation]:
        result = await self.session.execute(
            select(ComplianceObligation)
            .where(ComplianceObligation.document_id == document_id)
            .order_by(ComplianceObligation.id)
        )
        return result.scalars().all()

    async def list_for_assessment(self, document_id: int) -> Sequence[ComplianceObligation]:
        """Same as list_by_document but without the 1536-float embedding (Agent 4 never uses it)."""
        result = await self.session.execute(
            select(ComplianceObligation)
            .options(defer(ComplianceObligation.embedding))
            .where(ComplianceObligation.document_id == document_id)
            .order_by(ComplianceObligation.id)
        )
        return result.scalars().all()

    async def existing_ids(self, ids: list[int]) -> set[int]:
        """Which of these obligations still exist (a re-extraction may have replaced them mid-run)."""
        if not ids:
            return set()
        rows = await self.session.execute(select(ComplianceObligation.id).where(ComplianceObligation.id.in_(ids)))
        return set(rows.scalars().all())

    async def count_by_document(self, document_id: int) -> int:
        result = await self.session.execute(
            select(func.count()).select_from(ComplianceObligation).where(ComplianceObligation.document_id == document_id)
        )
        return int(result.scalar_one())

    async def snapshot_by_document(self, document_id: int, superseded_by_hash: str | None,
                                   superseded_by_version: str | None, keep: int = 5) -> int:
        """Copy the current obligations (and what they are mapped to) into regulation_obligation_versions.

        Called by Agent 2 right before it replaces them, so Agent 5 can compare old and new. Skipped when the same file
        already caused a snapshot (forced re-extraction, self-heal) and when migration 004 has not been applied.
        """
        try:
            async with self.session.begin_nested():
                last = (await self.session.execute(text(
                    "SELECT generation, superseded_by_hash FROM regulation_obligation_versions "
                    "WHERE document_id = :d ORDER BY generation DESC LIMIT 1"), {"d": document_id})).first()
                if last and last.superseded_by_hash == superseded_by_hash:
                    return 0
                generation = (last.generation if last else 0) + 1
                result = await self.session.execute(_SNAPSHOT_SQL, {
                    "doc": document_id, "generation": generation, "hash": superseded_by_hash,
                    "version": superseded_by_version})
                count = result.rowcount or 0
                if count:
                    await self.session.execute(text(
                        "DELETE FROM regulation_obligation_versions WHERE document_id = :d AND generation <= :g"),
                        {"d": document_id, "g": generation - keep})
                return count
        except ProgrammingError as exc:
            log.warning("Previous-version snapshot skipped; apply sql/004_agent5_impact_assessment.sql",
                        extra={"document_id": document_id, "error": str(exc.orig)[:200]})
            return 0

    async def delete_by_document(self, document_id: int) -> int:
        """Old obligations are replaced on re-extraction. Mappings and gap assessments go with them (ON DELETE CASCADE)."""
        result = await self.session.execute(
            delete(ComplianceObligation).where(ComplianceObligation.document_id == document_id)
        )
        return result.rowcount or 0

    async def bulk_create(self, obligations: list[ComplianceObligation]) -> list[ComplianceObligation]:
        self.session.add_all(obligations)
        await self.session.flush()  # populates ids
        return obligations
