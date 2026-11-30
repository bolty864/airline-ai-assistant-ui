import asyncio
import json
from types import SimpleNamespace

import pytest

from agents.policy_drafting_agent import PolicyDraftingAgent
from services.policy_drafting_service import PolicyDraftingService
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
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.payload)))],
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
