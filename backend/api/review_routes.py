from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from agents.compliance_review_agent import ComplianceReviewAgent
from api.review_dependencies import get_actor, get_review_agent
from schemas.review_schemas import (ApproveRequest, AssignRequest, AuditEntryOut, AuditVerifyOut, BulkCreateOut,
                                    BulkCreateRequest, BulkCreateSkipped, CommentCreateRequest, CommentOut,
                                    EscalateRequest, RejectRequest, RequestChangesRequest, ResubmitRequest,
                                    ReviewCreateRequest, ReviewDecisionOut, ReviewDetailOut, ReviewList, ReviewOut,
                                    ReviewStatsOut, SlaSweepOut)
from services.review_exceptions import PermissionDeniedError
from services.review_workflow import ACTIONABLE_STATUSES, Actor, EntityType, Priority, ReviewStatus

router = APIRouter(prefix="/api/reviews", tags=["Agent 6 - Compliance Officer Review"])

_ERRORS = {401: {}, 403: {}, 404: {}, 409: {}, 422: {}}


def _page(items, total: int, limit: int, offset: int) -> ReviewList:
    return ReviewList(total=total, limit=limit, offset=offset, items=[ReviewOut.model_validate(r) for r in items])


# ------------------------------------------------------------------ create
@router.post("/create", response_model=ReviewOut, status_code=status.HTTP_201_CREATED, responses=_ERRORS)
async def create_review(body: ReviewCreateRequest, actor: Actor = Depends(get_actor),
                        agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Queue one AI-generated artifact for human review. The artifact moves to IN_REVIEW (not official yet)."""
    review = await agent.create_review(actor, body.entity_type, body.entity_id,
                                       assigned_reviewer=body.assigned_reviewer, priority=body.priority,
                                       due_at=body.due_at, notes=body.notes, submitted_by=body.submitted_by)
    return ReviewOut.model_validate(review)


@router.post("/create-bulk", response_model=BulkCreateOut, responses=_ERRORS)
async def create_reviews_for_document(body: BulkCreateRequest, actor: Actor = Depends(get_actor),
                                      agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Queue every DRAFT / REJECTED obligation, mapping, gap, impact and remediation task of a document."""
    result = await agent.submit_document(actor, body.document_id, body.entity_types, submitted_by=body.submitted_by)
    return BulkCreateOut(
        document_id=body.document_id, created_count=len(result["created"]), skipped_count=len(result["skipped"]),
        created=[ReviewOut.model_validate(r) for r in result["created"]],
        skipped=[BulkCreateSkipped(**s) for s in result["skipped"]])


# ------------------------------------------------------------------ queues (static paths before /{review_id})
@router.get("/pending", response_model=ReviewList)
async def pending_reviews(
    reviewer: str | None = Query(None, description="Only reviews assigned to this reviewer"),
    entity_type: EntityType | None = None,
    priority: Priority | None = None,
    document_id: int | None = None,
    overdue_only: bool = False,
    include_rework: bool = Query(False, description="Also list reviews waiting for the submitter's rework"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    agent: ComplianceReviewAgent = Depends(get_review_agent),
):
    """Reviews waiting for a decision (PENDING, UNDER_REVIEW), most urgent first."""
    statuses = {s.value for s in ACTIONABLE_STATUSES}
    if include_rework:
        statuses.add(ReviewStatus.REWORK_REQUIRED.value)
    items, total = await agent.list_reviews(
        statuses=sorted(statuses), reviewer=reviewer, entity_type=entity_type.value if entity_type else None,
        priority=priority.value if priority else None, document_id=document_id, overdue_only=overdue_only,
        limit=limit, offset=offset)
    return _page(items, total, limit, offset)


@router.get("/stats", response_model=ReviewStatsOut)
async def review_stats(agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Counters for the compliance dashboard (pending approvals, overdue, escalated, published)."""
    return ReviewStatsOut(**await agent.stats())


@router.get("", response_model=ReviewList)
async def list_reviews(
    review_status: ReviewStatus | None = None,
    reviewer: str | None = None,
    entity_type: EntityType | None = None,
    priority: Priority | None = None,
    document_id: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    agent: ComplianceReviewAgent = Depends(get_review_agent),
):
    items, total = await agent.list_reviews(
        statuses=[review_status.value] if review_status else None, reviewer=reviewer,
        entity_type=entity_type.value if entity_type else None, priority=priority.value if priority else None,
        document_id=document_id, limit=limit, offset=offset)
    return _page(items, total, limit, offset)


@router.post("/sla-check", response_model=SlaSweepOut, responses=_ERRORS)
async def run_sla_check(actor: Actor = Depends(get_actor), agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Escalate every overdue review now (the background loop does this periodically)."""
    if not actor.is_senior:
        raise PermissionDeniedError("Only a senior compliance officer can trigger the SLA sweep")
    escalated = await agent.run_sla_check()
    return SlaSweepOut(escalated_count=len(escalated), review_ids=[r.id for r in escalated])


# ------------------------------------------------------------------ decisions
@router.post("/start/{review_id}", response_model=ReviewOut, responses=_ERRORS)
async def start_review(review_id: int, actor: Actor = Depends(get_actor),
                       agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Claim a review (PENDING -> UNDER_REVIEW)."""
    return ReviewOut.model_validate(await agent.start_review(review_id, actor))


@router.post("/approve/{review_id}", response_model=ReviewDecisionOut, responses=_ERRORS)
async def approve_review(review_id: int, body: ApproveRequest | None = None, actor: Actor = Depends(get_actor),
                         agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Approve and (by default) publish: the artifact becomes ACTIVE. Refused if it changed since submission."""
    body = body or ApproveRequest()
    return await agent.approve(review_id, actor, body.remarks, body.publish)


@router.post("/reject/{review_id}", response_model=ReviewDecisionOut, responses=_ERRORS)
async def reject_review(review_id: int, body: RejectRequest, actor: Actor = Depends(get_actor),
                        agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Reject: final for this review. The artifact is marked REJECTED and never becomes ACTIVE."""
    return await agent.reject(review_id, actor, body.remarks)


@router.post("/request-changes/{review_id}", response_model=ReviewDecisionOut, responses=_ERRORS)
async def request_changes(review_id: int, body: RequestChangesRequest, actor: Actor = Depends(get_actor),
                          agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Send back for rework (REWORK_REQUIRED). After rework, call POST /resubmit/{review_id}."""
    return await agent.request_changes(review_id, actor, body.remarks)


@router.post("/resubmit/{review_id}", response_model=ReviewOut, responses=_ERRORS)
async def resubmit_review(review_id: int, body: ResubmitRequest | None = None, actor: Actor = Depends(get_actor),
                          agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Re-queue a REWORK_REQUIRED review; the officer will see the reworked content."""
    return ReviewOut.model_validate(await agent.resubmit(review_id, actor, (body or ResubmitRequest()).remarks))


@router.post("/publish/{review_id}", response_model=ReviewDecisionOut, responses=_ERRORS)
async def publish_review(review_id: int, actor: Actor = Depends(get_actor),
                         agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Publish an APPROVED review that was approved with publish=false."""
    return await agent.publish(review_id, actor)


@router.post("/assign/{review_id}", response_model=ReviewOut, responses=_ERRORS)
async def assign_review(review_id: int, body: AssignRequest, actor: Actor = Depends(get_actor),
                        agent: ComplianceReviewAgent = Depends(get_review_agent)):
    return ReviewOut.model_validate(await agent.assign(review_id, actor, body.reviewer))


@router.post("/escalate/{review_id}", response_model=ReviewOut, responses=_ERRORS)
async def escalate_review(review_id: int, body: EscalateRequest, actor: Actor = Depends(get_actor),
                          agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Raise the review to the next level of the escalation chain; only senior officers can then decide it."""
    return ReviewOut.model_validate(await agent.escalate(review_id, actor, body.reason, body.escalate_to))


@router.post("/comment/{review_id}", response_model=CommentOut, status_code=status.HTTP_201_CREATED,
             responses=_ERRORS)
async def add_comment(review_id: int, body: CommentCreateRequest, actor: Actor = Depends(get_actor),
                      agent: ComplianceReviewAgent = Depends(get_review_agent)):
    return CommentOut.model_validate(await agent.add_comment(review_id, actor, body.text, body.comment_type))


# ------------------------------------------------------------------ read one
@router.get("/{review_id}", response_model=ReviewDetailOut, responses={404: {}})
async def get_review(review_id: int, agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Review with the content under review, comments, the audit trail and a staleness / integrity check."""
    d = await agent.get_review(review_id)
    review = d["review"]
    return ReviewDetailOut(
        review=ReviewOut.model_validate(review), snapshot=review.snapshot, stale=d["stale"],
        comments=[CommentOut.model_validate(c) for c in d["comments"]],
        audit_trail=[AuditEntryOut.model_validate(a) for a in d["audit_trail"]],
        audit_chain_valid=d["audit_chain_valid"], audit_chain_broken_at=d["audit_chain_broken_at"])


@router.get("/{review_id}/audit", response_model=list[AuditEntryOut], responses={404: {}})
async def get_audit_trail(review_id: int, agent: ComplianceReviewAgent = Depends(get_review_agent)):
    return [AuditEntryOut.model_validate(a) for a in await agent.audit_trail(review_id)]


@router.get("/{review_id}/audit/verify", response_model=AuditVerifyOut, responses={404: {}})
async def verify_audit_trail(review_id: int, agent: ComplianceReviewAgent = Depends(get_review_agent)):
    """Recompute the hash chain; any edited, removed or reordered audit entry is reported."""
    ok, broken, n = await agent.verify_audit(review_id)
    return AuditVerifyOut(review_id=review_id, chain_valid=ok, entries_checked=n, first_broken_entry_id=broken)
