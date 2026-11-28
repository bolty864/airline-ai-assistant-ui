from __future__ import annotations

from typing import Any


def _value(content: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = content.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return "Not specified in approved evidence"


class CitationService:
    @staticmethod
    def format(result: dict[str, Any]) -> dict[str, Any]:
        version = result["version"]
        content = version.content or {}
        return {
            "entity_type": version.entity_type,
            "entity_id": version.entity_id,
            "version": version.version_number,
            "regulation": _value(content, "regulation", "doc_code", "document_code", "regulation_code",
                                 "regulation_name", "title"),
            "clause": _value(content, "clause", "clause_ref", "section", "section_number"),
            "policy": _value(content, "policy", "policy_name", "target_policy", "policy_code"),
            "control": _value(content, "control", "control_name", "target_control", "target_code", "control_code"),
            "confidence": round(float(result["score"]), 4),
        }
