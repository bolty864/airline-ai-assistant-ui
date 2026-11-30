from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from agents.knowledge_governance_agent import KnowledgeGovernanceAgent
from services.archive_service import ArchiveService
from services.governance_exceptions import GovernanceConflictError, NotApprovedError
from services.publication_service import PublicationService
from settings import Settings


class _Session:
    def __init__(self, approval):
        self.approval = approval
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0

    async def execute(self, statement, params):
        return SimpleNamespace(
            mappings=lambda: SimpleNamespace(one_or_none=lambda: self.approval),
        )

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def flush(self):
        self.flushes += 1


class _Versions:
    def __init__(self, version):
        self.version = version

    async def get(self, version_id):
        return self.version if version_id == self.version.id else None

    async def get_published(self, entity_type, entity_id):
        return []


class _History:
    def __init__(self):
        self.records = []

    async def add(self, record):
        self.records.append(record)


class _Archives:
    def __init__(self):
        self.records = []

    async def find_for_version(self, version_id):
        return next((row for row in self.records if row.archived_version_id == version_id), None)

    async def add(self, record):
        self.records.append(record)


class _Embeddings:
    def __init__(self):
        self.published = []

    async def publish_version(self, version):
        self.published.append(version.id)


def test_agent7_publishes_approved_effective_version_and_exposes_service_methods():
    async def run():
        version = SimpleNamespace(
            id=7001,
            entity_type="POLICY",
            entity_id=7002,
            version_number="v1.0",
            version_status="APPROVED",
            lifecycle_status="APPROVED",
            approved_review_id=7003,
            effective_date=date.today(),
            expiry_date=None,
            published_by=None,
            published_at=None,
            embedding=[0.1, 0.2],
            search_text="Synthetic approved policy.",
            content={},
        )
        approval = {
            "entity_type": "KNOWLEDGE_VERSION",
            "entity_id": version.id,
            "review_status": "APPROVED",
        }
        session = _Session(approval)
        versions, history, embeddings = _Versions(version), _History(), _Embeddings()
        publication = PublicationService(session, versions, history, Settings())
        publication.embeddings = embeddings

        agent = object.__new__(KnowledgeGovernanceAgent)
        agent.session = session
        agent.versions = versions
        agent.publication = publication
        agent.settings = Settings()

        published, action = await agent.publish(version.id, "officer-1", "Approved")

        assert action == "PUBLISHED"
        assert published.version_status == "PUBLISHED"
        assert published.lifecycle_status == "ACTIVE"
        assert published.published_by == "officer-1"
        assert embeddings.published == [version.id]
        assert [row.action_type for row in history.records] == ["PUBLISHED"]
        assert session.flushes == 1 and session.commits == 1 and session.rollbacks == 0

        class _Search:
            async def search(self, query, entity_type, limit):
                return [{"query": query, "entity_type": entity_type, "limit": limit}]

        access_agent = KnowledgeGovernanceAgent(_Session(approval), Settings())
        archived_version = SimpleNamespace(
            id=8001, entity_type="POLICY", entity_id=8002, version_status="SUPERSEDED",
        )
        archive_session = _Session(approval)
        archive_repo = _Archives()
        access_agent.session = archive_session
        access_agent.archive_service = ArchiveService(
            archive_session, _Versions(archived_version), archive_repo, _History(), Settings(),
        )
        access_agent.search_service = _Search()
        archived = await access_agent.archive(8001, "obsolete", "officer-1")
        searched = await access_agent.search("retention", "POLICY", 5)

        assert archived.archived_version_id == 8001
        assert archived_version.version_status == "ARCHIVED"
        assert len(archive_repo.records) == 1
        assert archive_session.commits == 1 and archive_session.rollbacks == 0
        assert searched == [{"query": "retention", "entity_type": "POLICY", "limit": 5}]

    asyncio.run(run())


def test_agent7_does_not_allow_publishing_agent5_draft_before_final_company_kb_review():
    async def run():
        version = SimpleNamespace(
            id=7004,
            content={"workflow": {"stage": "AGENT5_POLICY_DRAFT"}},
        )
        agent = object.__new__(KnowledgeGovernanceAgent)
        agent.versions = _Versions(version)

        with pytest.raises(GovernanceConflictError, match="second independent"):
            await agent.publish(version.id, "officer-1", "Trying to bypass second review")

    asyncio.run(run())


def test_agent7_requires_the_second_stage_review_for_company_kb_publication():
    async def run():
        version = SimpleNamespace(
            id=7005,
            approved_review_id=None,
            content={"workflow": {"stage": "COMPANY_KB_FINAL_REVIEW"}},
        )
        agent = object.__new__(KnowledgeGovernanceAgent)
        agent.versions = _Versions(version)

        with pytest.raises(NotApprovedError, match="second-stage"):
            await agent.publish(version.id, "officer-2", "Trying to publish without final review")

    asyncio.run(run())


def test_agent7_scheduler_uses_version_repository_for_due_publications():
    async def run():
        version = SimpleNamespace(id=7006)

        class _ScheduledSession:
            async def execute(self, _statement):
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [version]))

        agent = KnowledgeGovernanceAgent(_ScheduledSession(), Settings())
        published = []

        async def publish(version_id, published_by, remarks):
            assert (version_id, published_by, remarks) == (
                version.id, "SYSTEM", "Automatic effective-date publication",
            )
            published.append(version)
            return version, "PUBLISHED"

        agent.publish = publish
        assert await agent.publish_due() == [version]
        assert published == [version]

    asyncio.run(run())
