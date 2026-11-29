"""Registry of the artifacts that can be reviewed, and how to read them.

Table and column names come only from this module (never from request input), so building SQL from them is safe.
`content_columns` define what a reviewer approves: they feed the snapshot, the staleness hash and the database
trigger fn_reopen_review_on_content_change (keep sql/005 in sync when you change them).
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from services.review_exceptions import ReviewValidationError
from services.review_workflow import EntityType, Priority


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def to_jsonable(content: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(content, default=_json_default, sort_keys=True))


def content_hash(content: dict[str, Any]) -> str:
    canonical = json.dumps(content, default=_json_default, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _clip(text: str | None, n: int = 110) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass(frozen=True)
class ParentRef:
    entity_type: EntityType
    fk_column: str                       # column of the child that points at the parent (may be NULL)


@dataclass(frozen=True)
class EntitySpec:
    entity_type: EntityType
    table: str
    content_columns: tuple[str, ...]
    document_expr: str                   # SQL (alias `e`) that yields the regulatory document id
    title: Callable[[dict[str, Any]], str]
    priority_column: str | None = None
    parent: ParentRef | None = None

    def priority_of(self, content: dict[str, Any]) -> Priority:
        return Priority.parse(content.get(self.priority_column)) if self.priority_column else Priority.MEDIUM


SPECS: dict[EntityType, EntitySpec] = {
    EntityType.OBLIGATION: EntitySpec(
        entity_type=EntityType.OBLIGATION,
        table="compliance_obligations",
        content_columns=("clause_ref", "obligation_text", "obligation_type", "owner_function", "severity",
                         "target_system", "citation", "confidence_score"),
        document_expr="e.document_id",
        title=lambda r: f"Obligation {r.get('clause_ref') or ''}: {_clip(r.get('obligation_text'))}".replace(
            "Obligation : ", "Obligation: "),
        priority_column="severity",
    ),
    EntityType.POLICY_MAPPING: EntitySpec(
        entity_type=EntityType.POLICY_MAPPING,
        table="obligation_mappings",
        content_columns=("obligation_id", "target_type", "target_id", "target_code", "target_doc_code", "link_type",
                         "relevance_score", "current_provision", "rationale"),
        document_expr="(SELECT o.document_id FROM compliance_obligations o WHERE o.id = e.obligation_id)",
        title=lambda r: (f"Mapping: obligation {r.get('obligation_id')} -> {r.get('target_type')} "
                         f"{r.get('target_code')} ({r.get('link_type')})"),
        parent=ParentRef(EntityType.OBLIGATION, "obligation_id"),
    ),
    EntityType.GAP_ASSESSMENT: EntitySpec(
        entity_type=EntityType.GAP_ASSESSMENT,
        table="compliance_gap_assessments",
        content_columns=("obligation_id", "mapping_id", "gap_type", "risk_rating", "coverage_score", "observation",
                         "recommendation", "confidence_score", "owner_function", "additional_gaps", "needs_review"),
        document_expr="(SELECT o.document_id FROM compliance_obligations o WHERE o.id = e.obligation_id)",
        title=lambda r: f"Gap: {r.get('gap_type')} ({r.get('risk_rating')}) - obligation {r.get('obligation_id')}",
        priority_column="risk_rating",
        parent=ParentRef(EntityType.OBLIGATION, "obligation_id"),
    ),
    EntityType.IMPACT_ANALYSIS: EntitySpec(
        entity_type=EntityType.IMPACT_ANALYSIS,
        table="regulation_change_impacts",
        content_columns=("clause_ref", "change_type", "old_clause", "new_clause", "risk_rating", "summary",
                         "remediation_action", "affected_controls", "affected_systems", "affected_teams",
                         "confidence_score", "new_obligation_id"),
        document_expr="e.document_id",
        title=lambda r: f"Impact: {r.get('change_type')} {r.get('clause_ref') or ''} ({r.get('risk_rating')})".replace(
            "  ", " "),
        priority_column="risk_rating",
        parent=ParentRef(EntityType.OBLIGATION, "new_obligation_id"),
    ),
    EntityType.REMEDIATION: EntitySpec(
        entity_type=EntityType.REMEDIATION,
        table="remediation_tasks",
        content_columns=("impact_id", "task_name", "owner_team", "priority", "due_days", "detail"),
        document_expr="(SELECT i.document_id FROM regulation_change_impacts i WHERE i.id = e.impact_id)",
        title=lambda r: f"Remediation: {_clip(r.get('task_name'))} [{r.get('owner_team') or 'unassigned'}]",
        priority_column="priority",
        parent=ParentRef(EntityType.IMPACT_ANALYSIS, "impact_id"),
    ),
    EntityType.KNOWLEDGE_VERSION: EntitySpec(
        entity_type=EntityType.KNOWLEDGE_VERSION,
        table="knowledge_versions",
        content_columns=("version_number", "effective_date", "expiry_date", "content", "search_text"),
        document_expr=(
            "CASE WHEN e.content->>'source_document_id' ~ '^[0-9]+$' "
            "THEN (e.content->>'source_document_id')::INTEGER ELSE NULL END"
        ),
        title=lambda r: f"Policy draft {r.get('version_number')}: "
        f"{_clip((r.get('content') or {}).get('policy_title'))}",
    ),
}


def get_spec(entity_type: EntityType | str) -> EntitySpec:
    try:
        return SPECS[EntityType(entity_type)]
    except (ValueError, KeyError) as exc:
        raise ReviewValidationError(
            f"Unsupported entity_type {entity_type!r}. Use one of: {', '.join(e.value for e in EntityType)}") from exc


@dataclass
class EntityState:
    """What the review needs to know about an artifact at one moment."""
    content: dict[str, Any]
    lifecycle_status: str
    document_id: int | None

    @property
    def snapshot(self) -> dict[str, Any]:
        return to_jsonable(self.content)

    @property
    def hash(self) -> str:
        return content_hash(self.content)
