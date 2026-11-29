import pytest

from agents.knowledge_policy_import_agent import KnowledgePolicyImportAgent
from services.governance_exceptions import GovernanceValidationError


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
