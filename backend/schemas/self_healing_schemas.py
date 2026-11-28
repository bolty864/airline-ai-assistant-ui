from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class RepositoryHealthOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    resource_key: str
    resource_type: str
    resource_id: str | None
    document_id: int | None
    issue_type: str
    detected_at: datetime | None
    recovery_status: str
    recovered_at: datetime | None
    expected_hash: str | None
    actual_hash: str | None
    details: dict[str, Any]


class RecoveryActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_key: str
    resource_type: str
    resource_id: str | None
    document_id: int | None
    issue_type: str
    detected_at: datetime
    recovery_status: str
    recovered_at: datetime | None
    details: dict[str, Any]


class RepositoryScanOut(BaseModel):
    scanned: int
    healthy: int
    issues_detected: int
    recovered: int
    failed: int
    skipped: bool = False
    statuses: list[RepositoryHealthOut]


class RepositoryStatusOut(BaseModel):
    total: int
    healthy: int
    issues: int
    failed: int
    resources: list[RepositoryHealthOut]


class RestoreResultOut(BaseModel):
    document_id: int
    issue_type: str
    detected_at: datetime | None
    recovery_status: str
    recovered_at: datetime | None

