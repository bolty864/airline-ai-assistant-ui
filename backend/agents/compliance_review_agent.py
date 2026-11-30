"""Agent 6: Compliance Officer Review Agent (human-in-the-loop governance).

Business rule: no obligation, mapping, gap assessment, impact analysis or remediation task becomes ACTIVE until a
Compliance Officer approves it.

Workflow
  AI result (Agents 2-5) -> review request PENDING -> officer claims it (UNDER_REVIEW)
  -> APPROVED / REJECTED / REWORK_REQUIRED -> audit log -> PUBLISHED (artifact becomes ACTIVE)

Every public method is one unit of work: the status change, the artifact's lifecycle change, comments and audit
entries commit together. Notifications go out after the commit and can never undo a decision.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from models.review_comment import ReviewComment
from models.review_request import ReviewRequest
from services.approval_service import ApprovalService
from services.audit_service import AuditService
from services.notification_service import NotificationEvent, NotificationService
from services.review_service import ReviewService
from services.review_workflow import (Actor, CommentType, Decision, EntityType, LIFECYCLE_FOR_STATUS, Priority,
                                      ReviewStatus)
from schemas.review_schemas import ReviewDecisionOut
from settings import Settings

log = logging.getLogger("aerocomply.review")

_DECISION_EVENT = {
    Decision.APPROVE: NotificationEvent.REVIEW_APPROVED,
    Decision.REJECT: NotificationEvent.REVIEW_REJECTED,
    Decision.REQUEST_CHANGES: NotificationEvent.CHANGES_REQUESTED,
}


class ComplianceReviewAgent:
    def __init__(self, session: AsyncSession, reviews: ReviewService, approvals: ApprovalService,
                 audit: AuditService, notifier: NotificationService, settings: Settings):
        self.session = session
        self.reviews = reviews
        self.approvals = approvals
        self.audit = audit
        self.notifier = notifier
        self.settings = settings

    @asynccontextmanager
    async def _unit_of_work(self) -> AsyncIterator[None]:
        try:
            yield
            await self.session.commit()
        except BaseException:
            await self.session.rollback()
            raise

    # ------------------------------------------------------------ submit
    async def create_review(self, actor: Actor, entity_type: EntityType, entity_id: int, *,
                            assigned_reviewer: str | None = None, priority: Priority | None = None,
                            due_at: datetime | None = None, notes: str | None = None,
                            submitted_by: str | None = None) -> ReviewRequest:
        async with self._unit_of_work():
            review = await self.reviews.create(actor, entity_type, entity_id, assigned_reviewer=assigned_reviewer,
                                               priority=priority, due_at=due_at, notes=notes,
                                               submitted_by=submitted_by)
        await self.notifier.notify(NotificationEvent.REVIEW_CREATED, review)
        return review

    async def submit_document(self, actor: Actor, document_id: int, entity_types: list[EntityType] | None = None,
                              *, submitted_by: str | None = None) -> dict[str, Any]:
        """Pipeline hand-off: queue every AI result of a regulatory document for human review."""
        async with self._unit_of_work():
            result = await self.reviews.create_for_document(actor, document_id, entity_types,
                                                            submitted_by=submitted_by)
        for review in result["created"]:
            await self.notifier.notify(NotificationEvent.REVIEW_CREATED, review)
        log.info("document submitted for review", extra={"document_id": document_id,
                                                         "created": len(result["created"]),
                                                         "skipped": len(result["skipped"])})
        return result

    # ------------------------------------------------------------ workflow
    async def start_review(self, review_id: int, actor: Actor) -> ReviewRequest:
        async with self._unit_of_work():
            return await self.approvals.start(review_id, actor)

    async def approve(self, review_id: int, actor: Actor, remarks: str | None = None,
                      publish: bool | None = None) -> ReviewDecisionOut:
        decision = await self._decide(review_id, actor, Decision.APPROVE, remarks, publish)
        if (decision.review_status == ReviewStatus.APPROVED.value
                and decision.entity_type == EntityType.KNOWLEDGE_VERSION.value):
            from services.knowledge_approval_workflow import KnowledgeApprovalWorkflow

            automation = await KnowledgeApprovalWorkflow(self.session, self.settings).process_approved_review(
                review_id, actor.user_id, remarks,
            )
            if automation:
                decision = decision.model_copy(update=automation)
        return decision

    async def reject(self, review_id: int, actor: Actor, remarks: str) -> ReviewDecisionOut:
        return await self._decide(review_id, actor, Decision.REJECT, remarks)

    async def request_changes(self, review_id: int, actor: Actor, remarks: str) -> ReviewDecisionOut:
        return await self._decide(review_id, actor, Decision.REQUEST_CHANGES, remarks)

    async def _decide(self, review_id: int, actor: Actor, decision: Decision, remarks: str | None,
                      publish: bool | None = None) -> ReviewDecisionOut:
        async with self._unit_of_work():
            review = await self.approvals.decide(review_id, actor, decision, remarks, publish=publish)
        await self.notifier.notify(_DECISION_EVENT[decision], review, decision_by=actor.user_id)
        if review.review_status == ReviewStatus.PUBLISHED.value:
            await self.notifier.notify(NotificationEvent.REVIEW_PUBLISHED, review)
        return self.decision_out(review)

    async def publish(self, review_id: int, actor: Actor) -> ReviewDecisionOut:
        async with self._unit_of_work():
            review = await self.approvals.publish(review_id, actor)
        await self.notifier.notify(NotificationEvent.REVIEW_PUBLISHED, review)
        return self.decision_out(review)

    async def resubmit(self, review_id: int, actor: Actor, remarks: str | None = None) -> ReviewRequest:
        async with self._unit_of_work():
            review = await self.reviews.resubmit(review_id, actor, remarks)
        await self.notifier.notify(NotificationEvent.REVIEW_RESUBMITTED, review)
        return review

    async def assign(self, review_id: int, actor: Actor, reviewer: str) -> ReviewRequest:
        async with self._unit_of_work():
            review = await self.reviews.assign(review_id, actor, reviewer)
        await self.notifier.notify(NotificationEvent.REVIEW_ASSIGNED, review)
        return review

    async def escalate(self, review_id: int, actor: Actor, reason: str,
                       escalate_to: str | None = None) -> ReviewRequest:
        async with self._unit_of_work():
            review = await self.approvals.escalate(review_id, actor, reason, escalate_to)
        await self.notifier.notify(NotificationEvent.REVIEW_ESCALATED, review, reason=reason)
        return review

    async def add_comment(self, review_id: int, actor: Actor, text: str, comment_type: CommentType) -> ReviewComment:
        async with self._unit_of_work():
            return await self.reviews.add_comment(review_id, actor, text, comment_type)

    async def run_sla_check(self) -> list[ReviewRequest]:
        """Escalate reviews whose due date has passed. Safe to run from several workers at once."""
        async with self._unit_of_work():
            escalated = await self.approvals.escalate_overdue()
        for review in escalated:
            await self.notifier.notify(NotificationEvent.REVIEW_ESCALATED, review, reason="SLA breached")
        if escalated:
            log.warning("SLA sweep escalated reviews", extra={"review_ids": [r.id for r in escalated]})
        return escalated

    # ------------------------------------------------------------ queries
    async def get_review(self, review_id: int) -> dict[str, Any]:
        return await self.reviews.detail(review_id)

    async def list_reviews(self, **filters: Any) -> tuple[list[ReviewRequest], int]:
        return await self.reviews.list_reviews(**filters)

    async def audit_trail(self, review_id: int):
        await self.reviews.require(review_id)
        return await self.audit.trail(review_id)

    async def verify_audit(self, review_id: int) -> tuple[bool, int | None, int]:
        await self.reviews.require(review_id)
        return await self.audit.verify(review_id)

    async def stats(self) -> dict[str, Any]:
        return await self.reviews.stats()

    # ------------------------------------------------------------ output contract
    @staticmethod
    def decision_out(review: ReviewRequest) -> ReviewDecisionOut:
        return ReviewDecisionOut(
            review_id=review.id, entity_type=review.entity_type, entity_id=review.entity_id,
            review_status=review.review_status, reviewer=review.decision_by or review.assigned_reviewer,
            comments=review.decision_remarks, published=review.review_status == ReviewStatus.PUBLISHED.value,
            published_at=review.published_at,
            artifact_status=LIFECYCLE_FOR_STATUS[ReviewStatus(review.review_status)].value)


async def review_sla_loop() -> None:
    """Background loop for lifespan(): periodically escalates overdue reviews, each sweep in its own session."""
    from agents.review_factory import build_review_agent
    from database import get_sessionmaker
    from settings import get_settings

    settings = get_settings()
    while True:
        try:
            async with get_sessionmaker()() as session:
                await build_review_agent(session, settings).run_sla_check()
        except asyncio.CancelledError:
            raise
        except Exception:                                  # noqa: BLE001 - keep the loop alive
            log.exception("review SLA sweep failed")
        with contextlib.suppress(Exception):
            await asyncio.sleep(settings.review_sla_poll_seconds)
