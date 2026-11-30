"""Approval decisions and escalation logic for Agent 6."""
from __future__ import annotations

from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from repositories.comment_repository import CommentRepository
from repositories.review_repository import ReviewRepository
from repositories.reviewable_entity_repository import ReviewableEntityRepository
from services.audit_service import AuditService
from services.review_entities import get_spec
from services.review_exceptions import (EntityNotFoundError, EscalationLimitError,
                                        InvalidTransitionError, PermissionDeniedError,
                                        ReviewValidationError, SegregationOfDutiesError, StaleReviewError)
from services.review_workflow import (ACTIONABLE_STATUSES, Actor, Decision, DECISION_ACTION,
                                      DECISION_COMMENT_TYPE, DECISION_TARGET, Lifecycle, ReviewAction,
                                      ReviewStatus, ensure_transition, utcnow)
from settings import Settings


class ApprovalService:
    def __init__(self, session: AsyncSession, reviews: ReviewRepository, comments: CommentRepository,
                 entities: ReviewableEntityRepository, audit: AuditService, settings: Settings):
        self.session = session
        self.reviews = reviews
        self.comments = comments
        self.entities = entities
        self.audit = audit
        self.settings = settings

    async def start(self, review_id: int, actor: Actor):
        if not actor.can_review:
            raise PermissionDeniedError("Only Compliance Officers can start reviews")
        review = await self.reviews.get_for_update(review_id)
        if review is None:
            from services.review_exceptions import ReviewNotFoundError
            raise ReviewNotFoundError(f"Review {review_id} not found")
        ensure_transition(review.review_status, ReviewStatus.UNDER_REVIEW)
        if review.assigned_reviewer and review.assigned_reviewer != actor.user_id and not actor.is_senior:
            raise PermissionDeniedError("This review is assigned to another reviewer")
        if review.submitted_by == actor.user_id:
            raise SegregationOfDutiesError("The submitter cannot claim their own review")
        state = await self.entities.fetch(get_spec(review.entity_type), review.entity_id)
        if state is None:
            raise EntityNotFoundError(f"{review.entity_type} {review.entity_id} no longer exists")
        self._require_independent_kb_approver(review, state.content, actor)
        review.review_status = ReviewStatus.UNDER_REVIEW.value
        review.reviewed_at = utcnow()
        review.assigned_reviewer = actor.user_id
        review.version += 1
        await self.session.flush()
        await self.entities.set_lifecycle(get_spec(review.entity_type), review.entity_id, Lifecycle.IN_REVIEW)
        await self.audit.record(review.id, ReviewAction.STARTED, actor.user_id,
                                from_status=ReviewStatus.PENDING.value, to_status=review.review_status)
        return review

    async def _require_stable(self, review, spec):
        state = await self.entities.fetch(spec, review.entity_id)
        if state is None:
            from services.review_exceptions import EntityNotFoundError
            raise EntityNotFoundError(f"{review.entity_type} {review.entity_id} no longer exists")
        if state.hash != review.snapshot_hash:
            raise StaleReviewError("The artifact changed after submission; rework and resubmit it")
        return state

    @staticmethod
    def _require_independent_kb_approver(review, content, actor: Actor) -> None:
        workflow = (content or {}).get("workflow") or {}
        if (review.entity_type == "KNOWLEDGE_VERSION"
                and workflow.get("stage") == "COMPANY_KB_FINAL_REVIEW"
                and workflow.get("first_approved_by") == actor.user_id):
            raise SegregationOfDutiesError(
                "The company KB's final approval must be completed by someone other than the first approver"
            )

    async def decide(self, review_id: int, actor: Actor, decision: Decision, remarks: str | None,
                     publish: bool | None = None):
        if not actor.can_review:
            raise PermissionDeniedError("Only Compliance Officers can make decisions")
        review = await self.reviews.get_for_update(review_id)
        if review is None:
            from services.review_exceptions import ReviewNotFoundError
            raise ReviewNotFoundError(f"Review {review_id} not found")
        if ReviewStatus(review.review_status) not in ACTIONABLE_STATUSES:
            raise InvalidTransitionError(f"Review {review_id} is {review.review_status}; no decision is allowed")
        if review.assigned_reviewer and review.assigned_reviewer != actor.user_id and not actor.is_senior:
            raise PermissionDeniedError("This review is assigned to another reviewer")
        if review.submitted_by == actor.user_id:
            raise SegregationOfDutiesError("The submitter cannot decide their own review")

        spec = get_spec(review.entity_type)
        is_knowledge_version = review.entity_type == "KNOWLEDGE_VERSION"
        if is_knowledge_version and publish:
            raise ReviewValidationError("Knowledge versions are published by Agent 7, not by the review action")
        state = await self._require_stable(review, spec)
        self._require_independent_kb_approver(review, state.content, actor)
        workflow = (state.content or {}).get("workflow") or {}
        if (decision == Decision.APPROVE and workflow.get("stage") == "COMPANY_KB_FINAL_REVIEW"
                and state.content.get("effective_date") and state.content["effective_date"] <= date.today()):
            raise ReviewValidationError(
                "The scheduled effective date has passed; edit the draft to choose a future date before approval"
            )
        target = DECISION_TARGET[decision]
        ensure_transition(review.review_status, target)
        now = utcnow()
        old_status = review.review_status
        review.review_status = target.value
        review.reviewed_at = now
        review.decision_by = actor.user_id
        review.decision_remarks = remarks
        review.version += 1
        await self.session.flush()
        lifecycle = (Lifecycle.APPROVED if target == ReviewStatus.APPROVED else
                     Lifecycle.REJECTED if target == ReviewStatus.REJECTED else Lifecycle.REWORK_REQUIRED)
        await self.entities.set_lifecycle(spec, review.entity_id, lifecycle, review_id=review.id)
        if remarks:
            await self.comments.add(review.id, actor.user_id, remarks, DECISION_COMMENT_TYPE[decision].value)
        await self.audit.record(review.id, DECISION_ACTION[decision], actor.user_id, remarks=remarks,
                                from_status=old_status, to_status=review.review_status)

        should_publish = (False if is_knowledge_version else
                          self.settings.review_auto_publish_on_approval if publish is None else publish)
        if target == ReviewStatus.APPROVED and should_publish:
            await self.publish(review.id, actor)
        return review

    async def publish(self, review_id: int, actor: Actor):
        if not actor.can_review:
            raise PermissionDeniedError("Only Compliance Officers can publish reviews")
        review = await self.reviews.get_for_update(review_id)
        if review is None:
            from services.review_exceptions import ReviewNotFoundError
            raise ReviewNotFoundError(f"Review {review_id} not found")
        ensure_transition(review.review_status, ReviewStatus.PUBLISHED)
        if review.submitted_by == actor.user_id:
            raise SegregationOfDutiesError("The submitter cannot publish their own review")
        now = utcnow()
        old_status = review.review_status
        review.review_status = ReviewStatus.PUBLISHED.value
        review.published_at = now
        review.published_by = actor.user_id
        review.version += 1
        await self.session.flush()
        await self.entities.set_lifecycle(get_spec(review.entity_type), review.entity_id, Lifecycle.ACTIVE,
                                          review_id=review.id, published_by=actor.user_id, published_at=now)
        await self.audit.record(review.id, ReviewAction.PUBLISHED, actor.user_id,
                                from_status=old_status, to_status=review.review_status)
        return review

    async def escalate(self, review_id: int, actor: Actor, reason: str, escalate_to: str | None = None):
        if not actor.is_senior:
            raise PermissionDeniedError("Only senior officers can escalate reviews")
        review = await self.reviews.get_for_update(review_id)
        if review is None:
            from services.review_exceptions import ReviewNotFoundError
            raise ReviewNotFoundError(f"Review {review_id} not found")
        if ReviewStatus(review.review_status) not in ACTIONABLE_STATUSES:
            raise InvalidTransitionError(f"Review {review_id} is {review.review_status}; it cannot be escalated")
        if review.escalation_level >= self.settings.review_escalation_levels:
            raise EscalationLimitError("This review has reached the configured escalation limit")
        review.escalation_level += 1
        review.escalated_to = escalate_to
        review.escalated_at = utcnow()
        review.version += 1
        await self.session.flush()
        await self.audit.record(review.id, ReviewAction.ESCALATED, actor.user_id, remarks=reason,
                                details={"escalate_to": escalate_to, "level": review.escalation_level})
        return review

    async def escalate_overdue(self):
        now = utcnow()
        reviews = await self.reviews.lock_overdue(now, self.settings.review_escalation_levels)
        escalated = []
        for review in reviews:
            review.escalation_level += 1
            review.escalated_at = now
            review.version += 1
            await self.session.flush()
            await self.audit.record(review.id, ReviewAction.ESCALATED, "SYSTEM",
                                    remarks="SLA breached", details={"level": review.escalation_level})
            escalated.append(review)
        return escalated
