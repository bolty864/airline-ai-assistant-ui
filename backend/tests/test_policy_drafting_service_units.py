import asyncio
import json
from datetime import date
from types import SimpleNamespace

import pytest

from agents.policy_drafting_agent import PolicyDraftRequestError, PolicyDraftingAgent
from models import ComplianceObligation, RegulatoryDocument
from schemas.policy_drafting_schemas import PolicyDraftRequest
from services.policy_drafting_service import PolicyDraftGenerationError, PolicyDraftingService
from settings import Settings


def test_policy_draft_validation_normalizes_and_limits_action_plan():
    raw = {
        "policy_section": "  Retention\ncontrols  ",
        "sop_update": "  Record approval  ",
        "control_update": "  Verify the schedule  ",
        "action_plan": [
            {"task": f"Task {index}", "owner": " Team ", "evidence": " Evidence "}
            for index in range(12)
        ],
        "rationale": "  Based on the cited obligation.  ",
    }

    result = PolicyDraftingService.validate(raw)

    assert result["policy_section"] == "Retention controls"
    assert result["sop_update"] == "Record approval"
    assert len(result["action_plan"]) == 10
    assert result["action_plan"][0] == {
        "task": "Task 0", "owner": "Team", "evidence": "Evidence",
    }


def test_policy_draft_validation_rejects_empty_policy_section():
    with pytest.raises(ValueError, match="policy_section must not be empty"):
        PolicyDraftingService.validate({
            "policy_section": " ",
            "sop_update": "",
            "control_update": "",
            "action_plan": [],
            "rationale": "",
        })


def test_new_policy_section_requires_an_operative_sentence():
    raw = {
        "policy_section": "New Policy Section: Compliance with orders",
        "sop_update": "",
        "control_update": "",
        "action_plan": [],
        "rationale": "",
    }

    with pytest.raises(ValueError, match="complete policy sentence"):
        PolicyDraftingService.validate(raw, require_operative_clause=True)

    raw["policy_section"] += ": CARE Airlines shall comply with each applicable order issued to it."
    assert "shall comply" in PolicyDraftingService.validate(
        raw, require_operative_clause=True,
    )["policy_section"]
    raw["control_update"] = "Perform quarterly checks"
    with pytest.raises(ValueError, match="unsupported SOP, control, or action-plan"):
        PolicyDraftingService.validate(raw, require_operative_clause=True)


def test_policy_draft_validation_rejects_non_object_response():
    with pytest.raises(ValueError):
        PolicyDraftingService.validate([])


def test_policy_draft_validation_rejects_non_array_action_plan():
    with pytest.raises(ValueError, match="action_plan must be an array"):
        PolicyDraftingService.validate({
            "policy_section": "Policy",
            "action_plan": "not an array",
        })


def test_policy_draft_version_numbers_increment_minor_version():
    assert PolicyDraftingAgent._next_version(None) == "v1.0"
    assert PolicyDraftingAgent._next_version("v1.9") == "v1.10"


def test_policy_drafting_accepts_unmapped_obligation_for_explicit_new_section():
    async def run():
        regulatory_document = SimpleNamespace(
            id=5, title="Bharatiya Vayuyan Adhiniyam, 2024", regulator="MOCA", status="ACTIVE",
        )
        obligation = SimpleNamespace(
            id=4,
            document_id=5,
            mapping_status="UNMAPPED",
            clause_ref="18(4)",
            obligation_text="The airline shall comply with any direction contained in a notification.",
            citation="Every person shall comply with any direction contained in a notification.",
            owner_function="Internal Audit",
            severity="HIGH",
        )
        gap = SimpleNamespace(
            gap_type="Missing Control",
            risk_rating="CRITICAL",
            coverage_score=0,
            observation="No control is mapped.",
            recommendation="Define a control and update policy.",
        )
        policy = SimpleNamespace(
            id=1,
            doc_code="CARE_POLICY",
            title="CARE Enterprise Policy",
            sha256_hash="policy-hash",
        )

        class _Session:
            async def get(self, model, _identifier):
                return {
                    RegulatoryDocument: regulatory_document,
                    ComplianceObligation: obligation,
                }.get(model)

            async def scalar(self, _statement):
                self.scalar_calls += 1
                return gap if self.scalar_calls == 1 else policy

            async def execute(self, statement):
                assert "ORDER BY enterprise_chunks.chunk_index" in str(statement)
                return SimpleNamespace(all=lambda: [
                    SimpleNamespace(section_ref="1", heading="Purpose and Scope"),
                ])

            scalar_calls = 0

        session = _Session()
        agent = PolicyDraftingAgent(session, Settings(), generator=None)
        request = PolicyDraftRequest(
            obligation_id=4,
            policy_doc_code="CARE_POLICY",
            new_policy_section=True,
            effective_date=date.today(),
        )

        context = await agent._load_context(
            5, request.obligation_id, request.policy_doc_code, request.new_policy_section,
        )

        assert context["new_policy_section"] is True
        assert context["evidence"]["policy"]["new_section"] is True
        assert context["evidence"]["policy"]["source_sha256"] == "policy-hash"
        assert context["evidence"]["policy"]["existing_sections"] == [
            {"section_ref": "1", "heading": "Purpose and Scope"},
        ]
        assert context["sources"][0]["sections"] == []

    asyncio.run(run())


def test_policy_drafting_still_requires_mapping_for_existing_section_updates():
    async def run():
        regulatory_document = SimpleNamespace(id=5, status="ACTIVE")
        obligation = SimpleNamespace(id=4, document_id=5, mapping_status="UNMAPPED")

        class _Session:
            async def get(self, model, _identifier):
                return {RegulatoryDocument: regulatory_document, ComplianceObligation: obligation}.get(model)

        agent = PolicyDraftingAgent(_Session(), Settings(), generator=None)
        with pytest.raises(PolicyDraftRequestError, match="Map the obligation to a policy"):
            await agent._load_context(5, 4, "CARE_POLICY")

    asyncio.run(run())


def test_policy_drafting_service_uses_structured_response_and_returns_usage():
    class FakeClient:
        def __init__(self):
            payload = {
                "policy_section": "Updated requirement",
                "sop_update": "Update procedure",
                "control_update": "Add quarterly validation",
                "action_plan": [],
                "rationale": "Grounded in the provided evidence.",
            }
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            self.payload = payload
            self.request = None

        async def create(self, **kwargs):
            self.request = kwargs
            return SimpleNamespace(
                choices=[SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content=json.dumps(self.payload)),
                )],
                usage=SimpleNamespace(prompt_tokens=42, completion_tokens=18),
            )

    client = FakeClient()
    settings = Settings(azure_openai_deployment="gpt-5-nano")
    result = asyncio.run(PolicyDraftingService(client, settings).generate({"obligation": "retain records"}))

    assert result.policy_section == "Updated requirement"
    assert (result.prompt_tokens, result.completion_tokens) == (42, 18)
    assert client.request["response_format"]["json_schema"]["name"] == "policy_update_draft"
    assert client.request["max_completion_tokens"] == settings.policy_drafting_max_completion_tokens
    assert client.request["reasoning_effort"] == "low"
    assert "max_tokens" not in client.request and "temperature" not in client.request


def test_policy_drafting_service_reports_truncated_model_output():
    class TruncatedClient:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        async def create(self, **_kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(
                    finish_reason="length",
                    message=SimpleNamespace(content="", refusal=None),
                )],
                usage=SimpleNamespace(prompt_tokens=42, completion_tokens=3000),
            )

    with pytest.raises(PolicyDraftGenerationError, match="response_truncated"):
        asyncio.run(PolicyDraftingService(TruncatedClient(), Settings()).generate({"obligation": "comply"}))
