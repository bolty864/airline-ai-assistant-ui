from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openai import APIError, BadRequestError

from settings import Settings

log = logging.getLogger(__name__)

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "policy_drafting_prompt.txt"
DRAFT_SCHEMA = {
    "name": "policy_update_draft",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["policy_section", "sop_update", "control_update", "action_plan", "rationale"],
        "properties": {
            "policy_section": {"type": "string"},
            "sop_update": {"type": "string"},
            "control_update": {"type": "string"},
            "action_plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["task", "owner", "evidence"],
                    "properties": {
                        "task": {"type": "string"},
                        "owner": {"type": "string"},
                        "evidence": {"type": "string"},
                    },
                },
            },
            "rationale": {"type": "string"},
        },
    },
}


class PolicyDraftGenerationError(Exception):
    pass


@dataclass(frozen=True)
class PolicyDraft:
    policy_section: str
    sop_update: str
    control_update: str
    action_plan: list[dict[str, str]]
    rationale: str
    model: str
    prompt_tokens: int
    completion_tokens: int


class PolicyDraftingService:
    def __init__(self, client: Any, settings: Settings, prompt_path: Path = PROMPT_PATH):
        self.client = client
        self.deployment = settings.azure_openai_deployment
        self.max_completion_tokens = settings.policy_drafting_max_completion_tokens
        self.system_prompt = prompt_path.read_text(encoding="utf-8")

    async def generate(self, evidence: dict[str, Any]) -> PolicyDraft:
        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": json.dumps(evidence, ensure_ascii=True, default=str)},
        ]
        try:
            if self.deployment.lower().startswith("gpt-5"):
                response = await self.client.chat.completions.create(
                    model=self.deployment,
                    messages=messages,
                    max_completion_tokens=self.max_completion_tokens,
                    reasoning_effort="low",
                    response_format={"type": "json_schema", "json_schema": DRAFT_SCHEMA},
                )
            else:
                response = await self.client.chat.completions.create(
                    model=self.deployment,
                    messages=messages,
                    temperature=0,
                    max_tokens=self.max_completion_tokens,
                    response_format={"type": "json_schema", "json_schema": DRAFT_SCHEMA},
                )
        except BadRequestError as exc:
            raise PolicyDraftGenerationError(f"bad_request: {exc.message}"[:500]) from exc
        except APIError as exc:
            raise PolicyDraftGenerationError(f"api_error: {exc}"[:500]) from exc

        if not response.choices:
            raise PolicyDraftGenerationError("empty_response: the model returned no completion choices")
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise PolicyDraftGenerationError(
                f"response_truncated: increase POLICY_DRAFTING_MAX_COMPLETION_TOKENS "
                f"above {self.max_completion_tokens}"
            )
        if not choice.message.content:
            raise PolicyDraftGenerationError("empty_response: the model returned no structured content")

        try:
            raw = json.loads(choice.message.content)
            if not isinstance(raw, dict):
                raise ValueError("response must be a JSON object")
            policy_evidence = evidence.get("policy")
            draft = self.validate(
                raw,
                require_operative_clause=(
                    isinstance(policy_evidence, dict) and bool(policy_evidence.get("new_section"))
                ),
            )
        except (AttributeError, IndexError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            log.warning("Invalid policy draft response", extra={"error_type": type(exc).__name__})
            raise PolicyDraftGenerationError(f"invalid_response: {exc}"[:500]) from exc

        usage = response.usage
        return PolicyDraft(
            **draft,
            model=self.deployment,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
        )

    @staticmethod
    def validate(raw: Any, require_operative_clause: bool = False) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise ValueError("response must be a JSON object")
        policy_section = " ".join(str(raw.get("policy_section") or "").split())
        if not policy_section:
            raise ValueError("policy_section must not be empty")
        if len(policy_section) > 12000:
            raise ValueError("policy_section exceeds 12000 characters")
        if require_operative_clause:
            if "\ufffd" in policy_section:
                raise ValueError("new policy section contains invalid replacement characters")
            if not re.search(r"[.!?][\"')\]]*\s*$", policy_section):
                raise ValueError("new policy section must end with a complete policy sentence")

        raw_actions = raw.get("action_plan", [])
        if not isinstance(raw_actions, list):
            raise ValueError("action_plan must be an array")
        action_plan = []
        for item in raw_actions[:10]:
            if not isinstance(item, dict):
                raise ValueError("action_plan entries must be objects")
            task = " ".join(str(item.get("task") or "").split())
            if not task:
                continue
            action_plan.append({
                "task": task[:500],
                "owner": " ".join(str(item.get("owner") or "").split())[:100],
                "evidence": " ".join(str(item.get("evidence") or "").split())[:500],
            })

        result = {
            "policy_section": policy_section,
            "sop_update": " ".join(str(raw.get("sop_update") or "").split())[:6000],
            "control_update": " ".join(str(raw.get("control_update") or "").split())[:6000],
            "action_plan": action_plan,
            "rationale": " ".join(str(raw.get("rationale") or "").split())[:2000],
        }
        if require_operative_clause and (
            result["sop_update"] or result["control_update"] or result["action_plan"]
        ):
            raise ValueError("new policy section must not add unsupported SOP, control, or action-plan details")
        return result
