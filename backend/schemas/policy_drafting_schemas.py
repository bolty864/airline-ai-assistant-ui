from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class PolicyDraftRequest(BaseModel):
    obligation_id: int = Field(gt=0)
    policy_doc_code: str | None = Field(default=None, min_length=1, max_length=100)
    new_policy_section: bool = False
    effective_date: date
    expiry_date: date | None = None


class PolicyDraftOut(BaseModel):
    version_id: int
    version: str
    version_status: str
    policy_doc_code: str
    policy_title: str
    source_document_id: int
    obligation_id: int
    clause_ref: str | None
    effective_date: date
    content: dict[str, Any]
    sources: list[dict[str, Any]]
    next_steps: list[str]
