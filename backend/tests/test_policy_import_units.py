import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from agents.knowledge_governance_agent import KnowledgeGovernanceAgent
from agents.knowledge_policy_import_agent import KnowledgePolicyImportAgent
from repositories.version_repository import VersionRepository
from services.governance_exceptions import GovernanceValidationError
from settings import Settings


@pytest.mark.parametrize(
    ("source_version", "expected"),
    [("v1", "v1.0"), ("1.2", "v1.2"), (None, "v1.0")],
)
def test_policy_import_normalizes_initial_source_versions(source_version, expected):
    assert KnowledgePolicyImportAgent._normalize_version(source_version) == expected


@pytest.mark.parametrize(
    ("previous", "expected"),
    [("v1.0", "v1.1"), ("v1.9", "v1.10"), ("v4", "v5.0")],
)
def test_policy_import_advances_knowledge_versions(previous, expected):
    assert KnowledgePolicyImportAgent._next_version(previous) == expected


def test_policy_import_rejects_non_numeric_version():
    with pytest.raises(GovernanceValidationError, match="numeric vMajor.Minor"):
        KnowledgePolicyImportAgent._normalize_version("current")


def test_policy_import_orders_sections_by_chunk_index(monkeypatch):
    async def run():
        document = SimpleNamespace(
            id=17,
            doc_code="CARE_POLICY",
            title="CARE Policy",
            version_tag="v1.0",
        )
        chunks = [
            SimpleNamespace(chunk_index=2, section_ref="2", heading="Second", content="Second section."),
            SimpleNamespace(chunk_index=1, section_ref="1", heading="First", content="First section."),
        ]

        class _Session:
            async def scalar(self, _statement):
                return document

            async def scalars(self, statement):
                assert "ORDER BY enterprise_chunks.chunk_index" in str(statement)
                ordered_chunks = sorted(chunks, key=lambda chunk: chunk.chunk_index)
                return SimpleNamespace(all=lambda: ordered_chunks)

        async def list_for_entity(_self, _entity_type, _entity_id):
            return []

        async def create_version(_self, **kwargs):
            return SimpleNamespace(version_number=kwargs["version"], content=kwargs["content"])

        monkeypatch.setattr(VersionRepository, "list_for_entity", list_for_entity)
        monkeypatch.setattr(KnowledgeGovernanceAgent, "create_version", create_version)

        result = await KnowledgePolicyImportAgent(_Session(), Settings()).import_policy(
            "CARE_POLICY", date.today(), None,
        )

        assert [section["section_ref"] for section in result["content"]["sections"]] == ["1", "2"]

    asyncio.run(run())
