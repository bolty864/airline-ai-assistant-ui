from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SourceType = Literal["POSTGRESQL", "FILES", "BLOB"]
Classification = Literal["Personal Data", "Sensitive Personal Data", "Regulatory Data"]
RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]


class DataDiscoveryScanRequest(BaseModel):
    sources: list[SourceType] = Field(default_factory=lambda: ["POSTGRESQL", "FILES", "BLOB"], min_length=1)
    sample_rows: int = Field(default=1000, ge=1, le=5000)


class DataDiscoveryScanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scan_id: int
    status: str
    sources: list[str]
    summary: dict
    started_at: datetime
    completed_at: datetime | None


class DataDiscoveryFindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    scan_id: int
    source_type: str
    source: str
    location: str
    column_name: str
    data_type: str
    classification: str
    risk: str
    risk_score: int
    match_count: int
    confidence: float
    details: dict
    created_at: datetime


class DataDiscoveryReportOut(DataDiscoveryScanOut):
    pass


class DataDiscoveryDashboardOut(BaseModel):
    total_fields: int
    by_classification: dict[str, int]
    by_risk: dict[str, int]
    latest_scan: DataDiscoveryScanOut | None
