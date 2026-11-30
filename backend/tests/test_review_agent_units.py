from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from agents.compliance_review_agent import ComplianceReviewAgent
from services.approval_service import ApprovalService
from services.review_exceptions import ReviewValidationError, SegregationOfDutiesError
from services.review_workflow import Actor, Decision, Lifecycle, Role
from schemas.review_schemas import ReviewDecisionOut
from settings import Settings


class _Session:
    def __init__(self):
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def flush(self):
        self.flushes += 1


class _Reviews:
    def __init__(self, review):
        self.review = review

    async def get_for_update(self, review_id):
        return self.review if review_id == self.review.id else None


class _Entities:
    def __init__(self, content=None):
        self.lifecycle = []
        self.content = content

    async def fetch(self, spec, entity_id):
        return SimpleNamespace(hash="stable-snapshot", content=self.content)

    async def set_lifecycle(self, spec, entity_id, lifecycle, **kwargs):
        self.lifecycle.append(lifecycle)


class _Audit:
    async def record(self, *args, **kwargs):
        pass


class _Comments:
    async def add(self, *args, **kwargs):
        pass


class _Notifier:
    def __init__(self, session):
        self.session = session
        self.events = []

    async def notify(self, event, review, **kwargs):
        self.events.append((event.value, self.session.commits))


def test_agent6_claim_approve_and_publish_workflow():
    async def run():
        review = SimpleNamespace(
            id=7501,
            entity_type="GAP_ASSESSMENT",
            entity_id=8801,
            submitted_by="analyst-1",
            assigned_reviewer=None,
            review_status="PENDING",
            snapshot_hash="stable-snapshot",
            escalation_level=0,
            version=1,
        )
        session = _Session()
        entities = _Entities()
        notifier = _Notifier(session)
        settings = Settings(review_auto_publish_on_approval=True)
        audit = _Audit()
        approvals = ApprovalService(session, _Reviews(review), _Comments(), entities, audit, settings)
        agent = ComplianceReviewAgent(session, None, approvals, audit, notifier, settings)
        officer = Actor("officer-1", Role.COMPLIANCE_OFFICER)

        claimed = await agent.start_review(review.id, officer)
        claim_status = claimed.review_status
        decision = await agent.approve(review.id, officer)

        assert claim_status == "UNDER_REVIEW"
        assert decision.review_status == "PUBLISHED"
        assert decision.artifact_status == Lifecycle.ACTIVE.value
        assert decision.published is True
        assert entities.lifecycle == [Lifecycle.IN_REVIEW, Lifecycle.APPROVED, Lifecycle.ACTIVE]
        assert session.commits == 2 and session.rollbacks == 0
        assert notifier.events == [("REVIEW_APPROVED", 2), ("REVIEW_PUBLISHED", 2)]

    asyncio.run(run())


def test_final_company_kb_review_requires_a_different_reviewer():
    async def run():
        review = SimpleNamespace(
            id=7502,
            entity_type="KNOWLEDGE_VERSION",
            entity_id=8802,
            submitted_by="AI:KnowledgeApprovalWorkflow",
            assigned_reviewer="first-approver",
            review_status="PENDING",
            snapshot_hash="stable-snapshot",
            version=1,
        )
        session = _Session()
        entities = _Entities({
            "workflow": {
                "stage": "COMPANY_KB_FINAL_REVIEW",
                "first_approved_by": "first-approver",
            },
        })
        audit = _Audit()
        settings = Settings()
        approvals = ApprovalService(session, _Reviews(review), _Comments(), entities, audit, settings)
        agent = ComplianceReviewAgent(session, None, approvals, audit, _Notifier(session), settings)

        with pytest.raises(SegregationOfDutiesError, match="other than the first approver"):
            await agent.start_review(review.id, Actor("first-approver", Role.COMPLIANCE_OFFICER))

        assert review.review_status == "PENDING"
        assert session.rollbacks == 1

    asyncio.run(run())


def test_final_company_kb_approval_rejects_effective_date_today_or_earlier():
    async def run():
        review = SimpleNamespace(
            id=7503,
            entity_type="KNOWLEDGE_VERSION",
            entity_id=8803,
            submitted_by="AI:KnowledgeApprovalWorkflow",
            assigned_reviewer="second-approver",
            review_status="UNDER_REVIEW",
            snapshot_hash="stable-snapshot",
            version=1,
        )
        session = _Session()
        entities = _Entities({
            "effective_date": date.today(),
            "workflow": {
                "stage": "COMPANY_KB_FINAL_REVIEW",
                "first_approved_by": "first-approver",
            },
        })
        audit = _Audit()
        settings = Settings()
        approvals = ApprovalService(session, _Reviews(review), _Comments(), entities, audit, settings)

        with pytest.raises(ReviewValidationError, match="future date"):
            await approvals.decide(
                review.id,
                Actor("second-approver", Role.COMPLIANCE_OFFICER),
                Decision.APPROVE,
                "Reviewed the staged company policy.",
            )

        assert review.review_status == "UNDER_REVIEW"

    asyncio.run(run())


def test_approving_agent5_knowledge_version_queues_second_company_kb_review(monkeypatch):
    from services.knowledge_approval_workflow import KnowledgeApprovalWorkflow

    calls = []

    async def decide(self, review_id, actor, decision, remarks, publish=None):
        return ReviewDecisionOut(
            review_id=review_id,
            entity_type="KNOWLEDGE_VERSION",
            entity_id=8804,
            review_status="APPROVED",
            published=False,
            artifact_status="APPROVED",
        )

    async def process(self, review_id, approved_by, remarks=None):
        calls.append((review_id, approved_by, remarks))
        return {
            "automation_action": "COMPANY_KB_DRAFT_QUEUED",
            "next_review_id": 7505,
            "effective_date": date(2026, 12, 15),
        }

    monkeypatch.setattr(ComplianceReviewAgent, "_decide", decide)
    monkeypatch.setattr(KnowledgeApprovalWorkflow, "process_approved_review", process)
    agent = object.__new__(ComplianceReviewAgent)
    agent.session = object()
    agent.settings = Settings()

    async def run():
        decision = await agent.approve(
            7504,
            Actor("first-approver", Role.COMPLIANCE_OFFICER),
            "Reviewed the proposed policy change.",
        )

        assert decision.automation_action == "COMPANY_KB_DRAFT_QUEUED"
        assert decision.next_review_id == 7505
        assert decision.effective_date == date(2026, 12, 15)
        assert calls == [(7504, "first-approver", "Reviewed the proposed policy change.")]

    asyncio.run(run())
