"""Builds the Compliance Officer Review Agent for a DB session (same pattern as agents/factory.py)."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from agents.compliance_review_agent import ComplianceReviewAgent
from repositories.approval_audit_repository import ApprovalAuditRepository
from repositories.comment_repository import CommentRepository
from repositories.review_repository import ReviewRepository
from repositories.reviewable_entity_repository import ReviewableEntityRepository
from services.approval_service import ApprovalService
from services.audit_service import AuditService
from services.notification_service import NotificationService
from services.review_service import ReviewService
from settings import Settings


def build_review_agent(session: AsyncSession, settings: Settings) -> ComplianceReviewAgent:
    reviews = ReviewRepository(session)
    comments = CommentRepository(session)
    entities = ReviewableEntityRepository(session)
    audit = AuditService(ApprovalAuditRepository(session), reviews)
    return ComplianceReviewAgent(
        session=session,
        reviews=ReviewService(session, reviews, comments, entities, audit, settings),
        approvals=ApprovalService(session, reviews, comments, entities, audit, settings),
        audit=audit,
        notifier=NotificationService(settings),
        settings=settings,
    )
