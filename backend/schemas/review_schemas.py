from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field

from services.review_workflow import (ACTIONABLE_STATUSES, CommentType, EntityType, Priority, ReviewStatus,
                                      ReviewType, utcnow)


# ---------------------------------------------------------------- requests
class ReviewCreateRequest(BaseModel):
    entity_type: EntityType
    entity_id: int = Field(gt=0)
    assigned_reviewer: str | None = Field(None, max_length=100, description="Omit to auto-assign (least loaded)")
    priority: Priority | None = Field(None, description="Omit to derive it from the artifact's risk / severity")
    due_at: datetime | None = Field(None, description="Omit to apply the SLA for the priority (UTC)")
    notes: str | None = Field(None, max_length=4000)
    submitted_by: str | None = Field(None, max_length=100, description="Honoured for SYSTEM / ANALYST callers only")


class BulkCreateRequest(BaseModel):
    document_id: int = Field(gt=0)
    entity_types: list[EntityType] | None = Field(None, description="Omit for all five types")
    submitted_by: str | None = Field(None, max_length=100)


class ApproveRequest(BaseModel):
    remarks: str | None = Field(None, max_length=4000, examples=["Verified against DGCA CAR section 4.2"])
    publish: bool | None = Field(None, description="Override REVIEW_AUTO_PUBLISH_ON_APPROVAL for this approval")


class RejectRequest(BaseModel):
    remarks: str = Field(min_length=5, max_length=4000)


class RequestChangesRequest(BaseModel):
    remarks: str = Field(min_length=5, max_length=4000)


class ResubmitRequest(BaseModel):
    remarks: str | None = Field(None, max_length=4000)


class AssignRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=100)


class EscalateRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)
    escalate_to: str | None = Field(None, max_length=100, description="Omit to use the escalation chain")


class CommentCreateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    comment_type: CommentType = CommentType.GENERAL


# ---------------------------------------------------------------- responses
class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: int
    document_id: int | None = None
    title: str | None = None
    priority: str
    submitted_by: str
    assigned_reviewer: str | None = None
    review_status: str
    submitted_at: datetime
    reviewed_at: datetime | None = None
    due_at: datetime | None = None
    escalation_level: int = 0
    escalated_to: str | None = None
    decision_by: str | None = None
    decision_remarks: str | None = None
    published_at: datetime | None = None
    published_by: str | None = None
    version: int = 1

    @computed_field  # type: ignore[prop-decorator]
    @property
    def review_type(self) -> ReviewType:
        return EntityType(self.entity_type).review_type

    @computed_field  # type: ignore[prop-decorator]
    @property
    def overdue(self) -> bool:
        return bool(self.due_at and self.due_at < utcnow()
                    and ReviewStatus(self.review_status) in ACTIONABLE_STATUSES)


class ReviewList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ReviewOut]


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    review_request_id: int
    reviewer: str
    comment_text: str
    comment_type: str
    created_at: datetime


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    review_request_id: int
    action: str
    performed_by: str
    remarks: str | None = None
    from_status: str | None = None
    to_status: str | None = None
    details: dict[str, Any] = {}
    created_at: datetime
    entry_hash: str


class ReviewDetailOut(BaseModel):
    review: ReviewOut
    snapshot: dict[str, Any] = Field(description="The content the officer is asked to approve")
    stale: bool = Field(False, description="The artifact changed after submission; approval will be refused")
    comments: list[CommentOut] = []
    audit_trail: list[AuditEntryOut] = []
    audit_chain_valid: bool = True
    audit_chain_broken_at: int | None = None


class ReviewDecisionOut(BaseModel):
    """Approval output contract: review_id, entity_type, entity_id, review_status, reviewer, comments, published."""

    review_id: int
    entity_type: str
    entity_id: int
    review_status: str
    reviewer: str | None = None
    comments: str | None = None
    published: bool
    published_at: datetime | None = None
    artifact_status: str = Field(description="Lifecycle of the artifact itself; only ACTIVE is official")
    automation_action: str | None = None
    next_review_id: int | None = None
    next_version_id: int | None = None
    effective_date: date | None = None


class BulkCreateSkipped(BaseModel):
    entity_type: str
    entity_id: int
    reason: str


class BulkCreateOut(BaseModel):
    document_id: int
    created_count: int
    skipped_count: int
    created: list[ReviewOut]
    skipped: list[BulkCreateSkipped]


class AuditVerifyOut(BaseModel):
    review_id: int
    chain_valid: bool
    entries_checked: int
    first_broken_entry_id: int | None = None


class ReviewStatsOut(BaseModel):
    by_status: dict[str, int]
    pending_total: int
    pending_by_entity_type: dict[str, int]
    pending_by_priority: dict[str, int]
    overdue: int
    escalated: int
    published_total: int


class SlaSweepOut(BaseModel):
    escalated_count: int
    review_ids: list[int]
