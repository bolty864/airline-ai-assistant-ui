"""Reads and updates the lifecycle of reviewable artifacts owned by Agents 2-5, without importing their models."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from services.review_entities import EntitySpec, EntityState, SPECS
from services.review_exceptions import EntityNotFoundError
from services.review_workflow import EntityType, Lifecycle


class ReviewableEntityRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def fetch(self, spec: EntitySpec, entity_id: int) -> EntityState | None:
        cols = ", ".join(f"e.{c}" for c in spec.content_columns)
        sql = text(f"SELECT {cols}, e.lifecycle_status AS _lifecycle, {spec.document_expr} AS _document_id "
                   f"FROM {spec.table} e WHERE e.id = :id")
        row = (await self.session.execute(sql, {"id": entity_id})).mappings().first()
        if row is None:
            return None
        data = dict(row)
        return EntityState(
            content={c: data[c] for c in spec.content_columns},
            lifecycle_status=data["_lifecycle"],
            document_id=data["_document_id"],
        )

    async def lifecycle_of(self, entity_type: EntityType, entity_id: int) -> str | None:
        spec = SPECS[entity_type]
        row = await self.session.execute(text(f"SELECT lifecycle_status FROM {spec.table} WHERE id = :id"),
                                         {"id": entity_id})
        return row.scalar_one_or_none()

    async def set_lifecycle(self, spec: EntitySpec, entity_id: int, lifecycle: Lifecycle, *,
                            review_id: int | None = None, published_by: str | None = None,
                            published_at: datetime | None = None, clear_publication: bool = True) -> None:
        """Update the artifact's lifecycle; raises if it no longer exists (the whole transaction then rolls back)."""
        if lifecycle == Lifecycle.ACTIVE:
            sql = (f"UPDATE {spec.table} SET lifecycle_status = :lc, published_at = :pat, published_by = :pby, "
                   f"approved_review_id = :rid WHERE id = :id")
            params = {"lc": lifecycle.value, "pat": published_at, "pby": published_by, "rid": review_id,
                      "id": entity_id}
        elif lifecycle == Lifecycle.APPROVED:
            sql = (f"UPDATE {spec.table} SET lifecycle_status = :lc, approved_review_id = :rid, "
                   f"published_at = NULL, published_by = NULL WHERE id = :id")
            params = {"lc": lifecycle.value, "rid": review_id, "id": entity_id}
        else:
            sql = (f"UPDATE {spec.table} SET lifecycle_status = :lc, published_at = NULL, published_by = NULL, "
                   f"approved_review_id = NULL WHERE id = :id")
            params = {"lc": lifecycle.value, "id": entity_id}
        result = await self.session.execute(text(sql), params)
        if result.rowcount == 0:
            raise EntityNotFoundError(f"{spec.entity_type.value} {entity_id} no longer exists")
        if spec.entity_type == EntityType.POLICY_MAPPING:
            # keep Agent 3's own review flag consistent (PROPOSED | CONFIRMED | REJECTED)
            flag = {Lifecycle.ACTIVE: "CONFIRMED", Lifecycle.REJECTED: "REJECTED"}.get(lifecycle, "PROPOSED")
            await self.session.execute(text("UPDATE obligation_mappings SET review_status = :s WHERE id = :id"),
                                       {"s": flag, "id": entity_id})

    async def ids_for_document(self, spec: EntitySpec, document_id: int,
                               lifecycles: tuple[Lifecycle, ...]) -> list[int]:
        sql = text(f"SELECT e.id FROM {spec.table} e WHERE {spec.document_expr} = :doc "
                   f"AND e.lifecycle_status IN :lcs ORDER BY e.id").bindparams(bindparam("lcs", expanding=True))
        rows = await self.session.execute(sql, {"doc": document_id, "lcs": [lc.value for lc in lifecycles]})
        return list(rows.scalars().all())
