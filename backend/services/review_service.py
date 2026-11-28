"""Review creation, assignment, comments, resubmission and queries (the decision logic is in approval_service)."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models.review_comment import ReviewComment
from models.review_request import ReviewRequest
from repositories.comment_repository import CommentRepository
from repositories.review_repository import ReviewRepository
from repositories.reviewable_entity_repository import ReviewableEntityRepository
from services.audit_service import AuditService
from services.review_entities import SPECS, get_spec
from services.review_exceptions import (DuplicateReviewError, EntityNotFoundError, EntityNotReviewableError,
                                        InvalidTransitionError, PermissionDeniedError, ReviewNotFoundError,
                                        ReviewValidationError)
from services.review_workflow import (ACTIONABLE_STATUSES, Actor, CommentType, EntityType, Lifecycle, Priority,
                                      REVIEWABLE_LIFECYCLES, ReviewAction, ReviewStatus, ensure_transition, utcnow)
from settings import Settings

log = logging.getLogger("aerocomply.review")


def csv_list(value: str) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


class ReviewService:
    def __init__(self, session: AsyncSession, reviews: ReviewRepository, comments: CommentRepository,
                 entities: ReviewableEntityRepository, audit: AuditService, settings: Settings):
        self.session = session
        self.reviews = reviews
        self.comments = comments
        self.entities = entities
        self.audit = audit
        self.settings = settings

    # ------------------------------------------------------------ helpers
    def sla_hours(self, priority: Priority) -> int:
        s = self.settings
        return {Priority.CRITICAL: s.review_sla_hours_critical, Priority.HIGH: s.review_sla_hours_high,
                Priority.MEDIUM: s.review_sla_hours_medium, Priority.LOW: s.review_sla_hours_low}[priority]

    async def _auto_assign(self) -> str | None:
        pool = csv_list(self.settings.review_reviewer_pool)
        if not pool:
            return None
        load = await self.reviews.open_counts(pool)
        return min(pool, key=lambda name: (load.get(name, 0), name))       # least loaded, then alphabetical

    async def require(self, review_id: int, *, for_update: bool = False) -> ReviewRequest:
        review = await (self.reviews.get_for_update(review_id) if for_update else self.reviews.get(review_id))
        if review is None:
            raise ReviewNotFoundError(f"Review {review_id} not found")
        return review

    # ------------------------------------------------------------ create
    async def create(self, actor: Actor, entity_type: EntityType, entity_id: int, *,
                     assigned_reviewer: str | None = None, priority: Priority | None = None,
                     due_at: datetime | None = None, notes: str | None = None,
                     submitted_by: str | None = None) -> ReviewRequest:
        if not actor.can_submit:
            raise PermissionDeniedError(f"Role {actor.role.value} may not submit items for review")
        spec = get_spec(entity_type)
        state = await self.entities.fetch(spec, entity_id)
        if state is None:
            raise EntityNotFoundError(f"{spec.entity_type.value} {entity_id} not found")
        if state.lifecycle_status not in {lc.value for lc in REVIEWABLE_LIFECYCLES}:
            raise EntityNotReviewableError(
                f"{spec.entity_type.value} {entity_id} is {state.lifecycle_status}; only DRAFT or REJECTED "
                f"artifacts can be submitted (an ACTIVE one returns to DRAFT automatically when its content changes)")
        existing = await self.reviews.find_open_for_entity(spec.entity_type.value, entity_id)
        if existing:
            raise DuplicateReviewError(
                f"{spec.entity_type.value} {entity_id} already has open review {existing.id} "
                f"({existing.review_status})")

        now = utcnow()
        prio = priority or spec.priority_of(state.content)
        # only agents / analysts may name another submitter (e.g. "AI:GapAssessmentAgent"); people submit as themselves
        submitter = submitted_by if (submitted_by and actor.role.value in {"SYSTEM", "ANALYST"}) else actor.user_id
        reviewer = assigned_reviewer or await self._auto_assign()
        review = ReviewRequest(
            entity_type=spec.entity_type.value, entity_id=entity_id, submitted_by=submitter,
            assigned_reviewer=reviewer, review_status=ReviewStatus.PENDING.value, submitted_at=now,
            document_id=state.document_id, title=spec.title(state.content)[:500], priority=prio.value,
            due_at=due_at or now + timedelta(hours=self.sla_hours(prio)), snapshot=state.snapshot,
            snapshot_hash=state.hash, version=1)
        try:
            await self.reviews.add(review)
        except IntegrityError as exc:                     # lost a race against the partial unique index
            raise DuplicateReviewError(f"{spec.entity_type.value} {entity_id} already has an open review") from exc

        await self.entities.set_lifecycle(spec, entity_id, Lifecycle.IN_REVIEW)
        await self.audit.record(review.id, ReviewAction.CREATED, actor.user_id, to_status=review.review_status,
                                details={"entity_type": review.entity_type, "entity_id": entity_id,
                                         "submitted_by": submitter, "priority": prio.value,
                                         "snapshot_hash": review.snapshot_hash})
        if reviewer:
            await self.audit.record(review.id, ReviewAction.ASSIGNED, actor.user_id,
                                    details={"assigned_reviewer": reviewer, "auto": assigned_reviewer is None})
        if notes:
            await self.comments.add(review.id, actor.user_id, notes, CommentType.GENERAL.value)
        return review

    async def create_for_document(self, actor: Actor, document_id: int, entity_types: list[EntityType] | None = None,
                                  *, submitted_by: str | None = None) -> dict[str, Any]:
        """Submit every DRAFT / REJECTED artifact of a document. One bad item never blocks the others."""
        created: list[ReviewRequest] = []
        skipped: list[dict[str, Any]] = []
        for etype in entity_types or list(EntityType):
            spec = SPECS[etype]
            ids = await self.entities.ids_for_document(spec, document_id, tuple(REVIEWABLE_LIFECYCLES))
            for entity_id in ids:
                try:
                    async with self.session.begin_nested():            # savepoint per item
                        created.append(await self.create(actor, etype, entity_id, submitted_by=submitted_by))
                except (DuplicateReviewError, EntityNotReviewableError, EntityNotFoundError) as exc:
                    skipped.append({"entity_type": etype.value, "entity_id": entity_id, "reason": str(exc)})
        return {"document_id": document_id, "created": created, "skipped": skipped}

    # ------------------------------------------------------------ assignment / comments
    async def assign(self, review_id: int, actor: Actor, reviewer: str) -> ReviewRequest:
        if not actor.can_review:
            raise PermissionDeniedError("Only Compliance Officers can assign reviews")
        review = await self.require(review_id, for_update=True)
        if ReviewStatus(review.review_status) not in ACTIONABLE_STATUSES:
            raise InvalidTransitionError(f"Review {review_id} is {review.review_status}; it can no longer be reassigned")
        if review.escalation_level > 0 and not actor.is_senior:
            raise PermissionDeniedError("Escalated reviews can only be reassigned by a senior officer")
        previous = review.assigned_reviewer
        review.assigned_reviewer = reviewer
        review.version += 1
        await self.session.flush()
        await self.audit.record(review.id, ReviewAction.ASSIGNED, actor.user_id,
                                details={"assigned_reviewer": reviewer, "previous": previous})
        return review

    async def add_comment(self, review_id: int, actor: Actor, text: str, comment_type: CommentType) -> ReviewComment:
        if not actor.can_submit:
            raise PermissionDeniedError(f"Role {actor.role.value} may not comment")
        if comment_type in (CommentType.APPROVAL_NOTE, CommentType.REJECTION_REASON, CommentType.SYSTEM):
            raise ReviewValidationError(f"{comment_type.value} comments are written by the workflow itself")
        review = await self.require(review_id, for_update=True)
        comment = await self.comments.add(review.id, actor.user_id, text, comment_type.value)
        await self.audit.record(review.id, ReviewAction.COMMENT_ADDED, actor.user_id, remarks=text,
                                details={"comment_id": comment.id, "comment_type": comment_type.value})
        return comment

    # ------------------------------------------------------------ resubmit after REWORK_REQUIRED
    async def resubmit(self, review_id: int, actor: Actor, remarks: str | None) -> ReviewRequest:
        """The artifact was reworked (re-generated or edited): refresh what the officer will see and re-queue it."""
        if not actor.can_submit:
            raise PermissionDeniedError(f"Role {actor.role.value} may not resubmit")
        review = await self.require(review_id, for_update=True)
        ensure_transition(review.review_status, ReviewStatus.PENDING)
        spec = get_spec(review.entity_type)
        state = await self.entities.fetch(spec, review.entity_id)
        if state is None:
            raise EntityNotFoundError(f"{review.entity_type} {review.entity_id} no longer exists")
        if state.hash == review.snapshot_hash:
            raise ReviewValidationError(
                "The artifact is unchanged since the officer asked for changes; rework it before resubmitting")
        now = utcnow()
        old_hash = review.snapshot_hash
        from_status = review.review_status
        review.review_status = ReviewStatus.PENDING.value
        review.snapshot, review.snapshot_hash = state.snapshot, state.hash
        review.title = spec.title(state.content)[:500]
        review.due_at = now + timedelta(hours=self.sla_hours(Priority.parse(review.priority)))
        review.reviewed_at = review.decision_by = review.decision_remarks = None
        review.version += 1
        await self.session.flush()
        await self.entities.set_lifecycle(spec, review.entity_id, Lifecycle.IN_REVIEW)
        if remarks:
            await self.comments.add(review.id, actor.user_id, remarks, CommentType.GENERAL.value)
        await self.audit.record(review.id, ReviewAction.RESUBMITTED, actor.user_id, remarks=remarks,
                                from_status=from_status, to_status=review.review_status,
                                details={"previous_snapshot_hash": old_hash, "snapshot_hash": review.snapshot_hash})
        return review

    # ------------------------------------------------------------ queries
    async def detail(self, review_id: int) -> dict[str, Any]:
        review = await self.require(review_id)
        comments = await self.comments.list_for_review(review_id)
        trail = await self.audit.trail(review_id)
        intact, broken_at, _ = await self.audit.verify(review_id)
        stale = False
        if ReviewStatus(review.review_status) in (ACTIONABLE_STATUSES | {ReviewStatus.APPROVED}):
            state = await self.entities.fetch(get_spec(review.entity_type), review.entity_id)
            stale = state is None or state.hash != review.snapshot_hash
        return {"review": review, "comments": comments, "audit_trail": trail, "stale": stale,
                "audit_chain_valid": intact, "audit_chain_broken_at": broken_at}

    async def list_reviews(self, **filters: Any) -> tuple[list[ReviewRequest], int]:
        filters["limit"] = max(1, min(filters.get("limit", 50), self.settings.review_page_size_max))
        return await self.reviews.list_reviews(now=utcnow(), **filters)

    async def stats(self) -> dict[str, Any]:
        by_status = await self.reviews.counts_by_status()
        by_type, by_priority, overdue, escalated = await self.reviews.actionable_breakdown(utcnow())
        return {"by_status": by_status, "pending_by_entity_type": by_type, "pending_by_priority": by_priority,
                "pending_total": by_status.get("PENDING", 0) + by_status.get("UNDER_REVIEW", 0),
                "overdue": overdue, "escalated": escalated, "published_total": by_status.get("PUBLISHED", 0)}
