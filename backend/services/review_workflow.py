"""Approval workflow engine: statuses, the state machine, roles and permission rules. Pure logic, no I/O."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from services.review_exceptions import InvalidTransitionError


def utcnow() -> datetime:
    """Naive UTC, matching the TIMESTAMP (without time zone) columns used across the platform."""
    return datetime.now(UTC).replace(tzinfo=None)


class ReviewStatus(StrEnum):
    PENDING = "PENDING"
    UNDER_REVIEW = "UNDER_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REWORK_REQUIRED = "REWORK_REQUIRED"
    PUBLISHED = "PUBLISHED"


class ReviewType(StrEnum):
    OBLIGATION_REVIEW = "OBLIGATION_REVIEW"
    POLICY_MAPPING_REVIEW = "POLICY_MAPPING_REVIEW"
    GAP_ASSESSMENT_REVIEW = "GAP_ASSESSMENT_REVIEW"
    IMPACT_ANALYSIS_REVIEW = "IMPACT_ANALYSIS_REVIEW"
    REMEDIATION_REVIEW = "REMEDIATION_REVIEW"
    KNOWLEDGE_VERSION_REVIEW = "KNOWLEDGE_VERSION_REVIEW"


class EntityType(StrEnum):
    OBLIGATION = "OBLIGATION"
    POLICY_MAPPING = "POLICY_MAPPING"
    GAP_ASSESSMENT = "GAP_ASSESSMENT"
    IMPACT_ANALYSIS = "IMPACT_ANALYSIS"
    REMEDIATION = "REMEDIATION"
    KNOWLEDGE_VERSION = "KNOWLEDGE_VERSION"

    @property
    def review_type(self) -> ReviewType:
        return ReviewType(f"{self.value}_REVIEW")


class Lifecycle(StrEnum):
    """Status of the reviewed artifact itself. Only ACTIVE artifacts are official."""
    DRAFT = "DRAFT"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    ACTIVE = "ACTIVE"
    REJECTED = "REJECTED"
    REWORK_REQUIRED = "REWORK_REQUIRED"


class Priority(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"

    @classmethod
    def parse(cls, value: object, default: "Priority | None" = None) -> "Priority":
        try:
            return cls(str(value).strip().upper())
        except ValueError:
            return default or cls.MEDIUM


PRIORITY_ORDER = [Priority.CRITICAL, Priority.HIGH, Priority.MEDIUM, Priority.LOW]


class ReviewAction(StrEnum):
    CREATED = "CREATED"
    ASSIGNED = "ASSIGNED"
    STARTED = "STARTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CHANGES_REQUESTED = "CHANGES_REQUESTED"
    RESUBMITTED = "RESUBMITTED"
    PUBLISHED = "PUBLISHED"
    DRAFT_UPDATED = "DRAFT_UPDATED"
    ESCALATED = "ESCALATED"
    COMMENT_ADDED = "COMMENT_ADDED"


class CommentType(StrEnum):
    GENERAL = "GENERAL"
    QUESTION = "QUESTION"
    CHANGE_REQUEST = "CHANGE_REQUEST"
    REJECTION_REASON = "REJECTION_REASON"
    APPROVAL_NOTE = "APPROVAL_NOTE"
    ESCALATION = "ESCALATION"
    SYSTEM = "SYSTEM"


class Decision(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    REQUEST_CHANGES = "REQUEST_CHANGES"


# ---------------------------------------------------------------- state machine
OPEN_STATUSES = frozenset({ReviewStatus.PENDING, ReviewStatus.UNDER_REVIEW, ReviewStatus.REWORK_REQUIRED,
                           ReviewStatus.APPROVED})
ACTIONABLE_STATUSES = frozenset({ReviewStatus.PENDING, ReviewStatus.UNDER_REVIEW})
TERMINAL_STATUSES = frozenset({ReviewStatus.REJECTED, ReviewStatus.PUBLISHED})

TRANSITIONS: dict[ReviewStatus, frozenset[ReviewStatus]] = {
    ReviewStatus.PENDING: frozenset({ReviewStatus.UNDER_REVIEW, ReviewStatus.APPROVED, ReviewStatus.REJECTED,
                                     ReviewStatus.REWORK_REQUIRED}),
    ReviewStatus.UNDER_REVIEW: frozenset({ReviewStatus.APPROVED, ReviewStatus.REJECTED,
                                          ReviewStatus.REWORK_REQUIRED}),
    ReviewStatus.REWORK_REQUIRED: frozenset({ReviewStatus.PENDING}),       # resubmitted after rework
    ReviewStatus.APPROVED: frozenset({ReviewStatus.PUBLISHED}),
    ReviewStatus.REJECTED: frozenset(),
    ReviewStatus.PUBLISHED: frozenset(),
}

DECISION_TARGET = {
    Decision.APPROVE: ReviewStatus.APPROVED,
    Decision.REJECT: ReviewStatus.REJECTED,
    Decision.REQUEST_CHANGES: ReviewStatus.REWORK_REQUIRED,
}

DECISION_ACTION = {
    Decision.APPROVE: ReviewAction.APPROVED,
    Decision.REJECT: ReviewAction.REJECTED,
    Decision.REQUEST_CHANGES: ReviewAction.CHANGES_REQUESTED,
}

DECISION_COMMENT_TYPE = {
    Decision.APPROVE: CommentType.APPROVAL_NOTE,
    Decision.REJECT: CommentType.REJECTION_REASON,
    Decision.REQUEST_CHANGES: CommentType.CHANGE_REQUEST,
}

# Status of the artifact that corresponds to each review status
LIFECYCLE_FOR_STATUS = {
    ReviewStatus.PENDING: Lifecycle.IN_REVIEW,
    ReviewStatus.UNDER_REVIEW: Lifecycle.IN_REVIEW,
    ReviewStatus.APPROVED: Lifecycle.APPROVED,
    ReviewStatus.PUBLISHED: Lifecycle.ACTIVE,
    ReviewStatus.REJECTED: Lifecycle.REJECTED,
    ReviewStatus.REWORK_REQUIRED: Lifecycle.REWORK_REQUIRED,
}

# Artifacts that may enter a (new) review
REVIEWABLE_LIFECYCLES = frozenset({Lifecycle.DRAFT, Lifecycle.REJECTED})


def ensure_transition(current: str, target: ReviewStatus) -> None:
    try:
        cur = ReviewStatus(current)
    except ValueError as exc:
        raise InvalidTransitionError(f"Unknown review status {current!r}") from exc
    if target not in TRANSITIONS[cur]:
        allowed = ", ".join(sorted(s.value for s in TRANSITIONS[cur])) or "none (final state)"
        raise InvalidTransitionError(f"Cannot move a review from {cur.value} to {target.value}. Allowed: {allowed}")


# ---------------------------------------------------------------- roles
class Role(StrEnum):
    SYSTEM = "SYSTEM"                                   # AI agents / schedulers
    ANALYST = "ANALYST"                                 # may submit and comment, never decide
    COMPLIANCE_OFFICER = "COMPLIANCE_OFFICER"
    SENIOR_COMPLIANCE_OFFICER = "SENIOR_COMPLIANCE_OFFICER"
    CHIEF_COMPLIANCE_OFFICER = "CHIEF_COMPLIANCE_OFFICER"


SENIOR_ROLES = frozenset({Role.SENIOR_COMPLIANCE_OFFICER, Role.CHIEF_COMPLIANCE_OFFICER})
REVIEWER_ROLES = frozenset({Role.COMPLIANCE_OFFICER}) | SENIOR_ROLES
SUBMITTER_ROLES = frozenset({Role.SYSTEM, Role.ANALYST}) | REVIEWER_ROLES


@dataclass(frozen=True)
class Actor:
    user_id: str
    role: Role

    @classmethod
    def system(cls, name: str = "AI:ComplianceReviewAgent") -> "Actor":
        return cls(name, Role.SYSTEM)

    @property
    def is_senior(self) -> bool:
        return self.role in SENIOR_ROLES

    @property
    def can_review(self) -> bool:
        return self.role in REVIEWER_ROLES

    @property
    def can_submit(self) -> bool:
        return self.role in SUBMITTER_ROLES
