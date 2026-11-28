from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.review_request import ReviewRequest
from services.review_workflow import ACTIONABLE_STATUSES, OPEN_STATUSES, PRIORITY_ORDER

_PRIORITY_RANK = case(*[(ReviewRequest.priority == p.value, i) for i, p in enumerate(PRIORITY_ORDER)], else_=9)


class ReviewRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, review: ReviewRequest) -> ReviewRequest:
        self.session.add(review)
        await self.session.flush()
        return review

    async def get(self, review_id: int) -> ReviewRequest | None:
        return await self.session.get(ReviewRequest, review_id)

    async def get_for_update(self, review_id: int) -> ReviewRequest | None:
        """Row lock: concurrent decisions on the same review are serialised; the loser sees the new status."""
        stmt = (select(ReviewRequest).where(ReviewRequest.id == review_id)
                .with_for_update().execution_options(populate_existing=True))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def lock(self, review_id: int) -> None:
        """Take the row lock without loading (and so without refreshing) the ORM object; used before audit writes."""
        await self.session.execute(select(ReviewRequest.id).where(ReviewRequest.id == review_id).with_for_update())

    async def find_open_for_entity(self, entity_type: str, entity_id: int) -> ReviewRequest | None:
        stmt = select(ReviewRequest).where(
            ReviewRequest.entity_type == entity_type, ReviewRequest.entity_id == entity_id,
            ReviewRequest.review_status.in_([s.value for s in OPEN_STATUSES]))
        return (await self.session.execute(stmt)).scalars().first()

    async def list_reviews(self, *, statuses: Sequence[str] | None = None, reviewer: str | None = None,
                           entity_type: str | None = None, priority: str | None = None,
                           document_id: int | None = None, overdue_only: bool = False,
                           limit: int = 50, offset: int = 0, now: datetime | None = None
                           ) -> tuple[list[ReviewRequest], int]:
        stmt = select(ReviewRequest)
        if statuses:
            stmt = stmt.where(ReviewRequest.review_status.in_(list(statuses)))
        if reviewer:
            stmt = stmt.where(ReviewRequest.assigned_reviewer == reviewer)
        if entity_type:
            stmt = stmt.where(ReviewRequest.entity_type == entity_type)
        if priority:
            stmt = stmt.where(ReviewRequest.priority == priority)
        if document_id is not None:
            stmt = stmt.where(ReviewRequest.document_id == document_id)
        if overdue_only:
            stmt = stmt.where(ReviewRequest.due_at < (now or datetime.utcnow()),
                              ReviewRequest.review_status.in_([s.value for s in ACTIONABLE_STATUSES]))
        total = (await self.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
        stmt = (stmt.order_by(_PRIORITY_RANK, ReviewRequest.due_at.asc().nulls_last(), ReviewRequest.id)
                .limit(limit).offset(offset))
        return list((await self.session.execute(stmt)).scalars().all()), total

    async def open_counts(self, reviewers: Sequence[str]) -> dict[str, int]:
        """Actionable reviews per reviewer (for least-loaded auto-assignment)."""
        if not reviewers:
            return {}
        stmt = (select(ReviewRequest.assigned_reviewer, func.count())
                .where(ReviewRequest.assigned_reviewer.in_(list(reviewers)),
                       ReviewRequest.review_status.in_([s.value for s in ACTIONABLE_STATUSES]))
                .group_by(ReviewRequest.assigned_reviewer))
        return {name: n for name, n in (await self.session.execute(stmt)).all()}

    async def lock_overdue(self, now: datetime, below_level: int, limit: int = 100) -> list[ReviewRequest]:
        stmt = (select(ReviewRequest)
                .where(ReviewRequest.review_status.in_([s.value for s in ACTIONABLE_STATUSES]),
                       ReviewRequest.due_at < now, ReviewRequest.escalation_level < below_level)
                .order_by(ReviewRequest.due_at).limit(limit)
                .with_for_update(skip_locked=True).execution_options(populate_existing=True))
        return list((await self.session.execute(stmt)).scalars().all())

    async def counts_by_status(self) -> dict[str, int]:
        rows = await self.session.execute(
            select(ReviewRequest.review_status, func.count()).group_by(ReviewRequest.review_status))
        return {status: n for status, n in rows.all()}

    async def actionable_breakdown(self, now: datetime) -> tuple[dict[str, int], dict[str, int], int, int]:
        """(by entity_type, by priority, overdue, escalated) over reviews that wait for a decision."""
        actionable = [s.value for s in ACTIONABLE_STATUSES]
        by_type = await self.session.execute(
            select(ReviewRequest.entity_type, func.count()).where(ReviewRequest.review_status.in_(actionable))
            .group_by(ReviewRequest.entity_type))
        by_prio = await self.session.execute(
            select(ReviewRequest.priority, func.count()).where(ReviewRequest.review_status.in_(actionable))
            .group_by(ReviewRequest.priority))
        overdue = (await self.session.execute(
            select(func.count()).where(ReviewRequest.review_status.in_(actionable),
                                       ReviewRequest.due_at < now))).scalar_one()
        escalated = (await self.session.execute(
            select(func.count()).where(ReviewRequest.review_status.in_(actionable),
                                       ReviewRequest.escalation_level > 0))).scalar_one()
        return dict(by_type.all()), dict(by_prio.all()), overdue, escalated
