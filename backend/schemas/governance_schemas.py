from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class VersionCreateRequest(BaseModel):
    entity_type: str = Field(min_length=1, max_length=100)
    entity_id: int = Field(gt=0)
    version: str = Field(min_length=1, max_length=50)
    status: str = "DRAFT"
    effective_date: date | None = None
    expiry_date: date | None = None
    previous_version_id: int | None = Field(default=None, gt=0)
    approved_review_id: int | None = Field(default=None, gt=0)
    content: dict[str, Any] = {}
    search_text: str | None = None


class ImportPolicyRequest(BaseModel):
    effective_date: date
    expiry_date: date | None = None


class DraftActionItem(BaseModel):
    task: str = Field(min_length=1, max_length=500)
    owner: str = Field(default="", max_length=100)
    evidence: str = Field(default="", max_length=500)


class CompanyKnowledgeDraftUpdate(BaseModel):
    review_id: int = Field(gt=0)
    effective_date: date
    policy_section: str = Field(min_length=1, max_length=12000)
    sop_update: str = Field(default="", max_length=6000)
    control_update: str = Field(default="", max_length=6000)
    action_plan: list[DraftActionItem] = Field(default_factory=list, max_length=10)
    rationale: str = Field(default="", max_length=2000)


class CompanyKnowledgeDraftUpdateOut(BaseModel):
    version_id: int
    review_id: int
    review_status: str
    effective_date: date
    draft_blob_path: str


class ImportablePolicyOut(BaseModel):
    doc_code: str
    title: str
    version_tag: str | None
    section_count: int


class PublishRequest(BaseModel):
    version_id: int = Field(gt=0)
    published_by: str = Field(min_length=1, max_length=100)
    remarks: str | None = Field(default=None, max_length=4000)


class ArchiveRequest(BaseModel):
    version_id: int = Field(gt=0)
    archive_reason: str = Field(min_length=1, max_length=4000)
    archived_by: str = Field(min_length=1, max_length=100)


class RollbackRequest(BaseModel):
    entity_type: str = Field(min_length=1, max_length=100)
    entity_id: int = Field(gt=0)
    version_id: int = Field(gt=0)
    rolled_back_by: str = Field(min_length=1, max_length=100)
    remarks: str | None = Field(default=None, max_length=4000)


class GovernanceVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: int
    version_number: str
    version_status: str
    effective_date: date | None
    expiry_date: date | None
    previous_version_id: int | None
    published_by: str | None
    published_at: datetime | None
    created_at: datetime | None


class PolicyImportOut(BaseModel):
    version: GovernanceVersionOut
    source_doc_code: str
    source_fingerprint: str
    section_count: int
    already_imported: bool
    content: dict[str, Any]


class PublicationHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: int
    version_id: int
    action_type: str
    action_by: str
    remarks: str | None
    created_at: datetime | None


class GovernanceSearchOut(BaseModel):
    version: GovernanceVersionOut
    score: float


class KnowledgeBaseDocumentOut(BaseModel):
    filename: str
    container: str
    sha256: str
    content: str
