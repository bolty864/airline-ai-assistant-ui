from __future__ import annotations

import hashlib
import io
import re
from pathlib import PurePosixPath
from typing import Any

from docx import Document

from services.blob_storage import BlobNotFoundError, BlobStorageService
from services.governance_exceptions import GovernanceConflictError, GovernanceValidationError
from settings import Settings

DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_KNOWLEDGE_BASE_BYTES = 20 * 1024 * 1024


class KnowledgeBaseDocumentService:
    def __init__(self, blob: BlobStorageService, settings: Settings):
        self.blob = blob
        self.settings = settings
        filename = PurePosixPath(settings.knowledge_base_document_name)
        if filename.name != settings.knowledge_base_document_name or filename.suffix.lower() != ".docx":
            raise ValueError("KNOWLEDGE_BASE_DOCUMENT_NAME must be a DOCX filename, not a path")
        self.filename = filename.name
        self.document_code = re.sub(r"[^A-Z0-9]+", "_", filename.stem.upper()).strip("_")

    @property
    def canonical_blob_path(self) -> str:
        return f"{self.settings.knowledge_base_blob_container}/policies/{self.filename}"

    def draft_blob_path(self, version: str) -> str:
        if not re.fullmatch(r"v\d+\.\d+", version, re.IGNORECASE):
            raise GovernanceValidationError("Draft version must use the vMajor.Minor format")
        draft_name = f"{PurePosixPath(self.filename).stem}-draft-{version}{PurePosixPath(self.filename).suffix}"
        return f"{self.settings.knowledge_base_blob_container}/policies/drafts/{draft_name}"

    def archive_blob_path(self, version: str) -> str:
        if not re.fullmatch(r"(?:v\d+\.\d+|legacy)", version, re.IGNORECASE):
            raise GovernanceValidationError("Archive version must use vMajor.Minor or legacy")
        archive_name = f"{PurePosixPath(self.filename).stem}-{version}{PurePosixPath(self.filename).suffix}"
        return f"{self.settings.knowledge_base_blob_container}/policies/archive/{archive_name}"

    async def get_document(self) -> dict[str, Any]:
        data = await self.blob.download(self.canonical_blob_path, max_bytes=MAX_KNOWLEDGE_BASE_BYTES)
        from agents.policy_mapping.documents import extract_lines

        text = "\n".join(extract_lines(self.filename, data)).strip()
        return {
            "filename": self.filename,
            "container": self.settings.knowledge_base_blob_container,
            "sha256": hashlib.sha256(data).hexdigest(),
            "content": text,
        }

    async def download_document(self) -> bytes:
        return await self.blob.download(self.canonical_blob_path, max_bytes=MAX_KNOWLEDGE_BASE_BYTES)

    async def create_draft(self, version: str, content: dict[str, Any], effective_date: str) -> dict[str, str]:
        original = await self.download_document()
        source_sha256 = hashlib.sha256(original).hexdigest()
        draft_data = self._render_draft(original, version, content, effective_date)
        draft_sha256 = hashlib.sha256(draft_data).hexdigest()
        draft_path = self.draft_blob_path(version)
        await self.blob.upload(draft_path, draft_data, draft_sha256, DOCX_CONTENT_TYPE)
        return {
            "document_code": self.document_code,
            "canonical_blob_path": self.canonical_blob_path,
            "draft_blob_path": draft_path,
            "source_sha256": source_sha256,
            "draft_sha256": draft_sha256,
            "version": version,
        }

    async def update_draft(
        self, version: str, content: dict[str, Any], effective_date: str, reference: dict[str, Any],
    ) -> dict[str, str]:
        self._validate_reference(reference)
        original = await self.download_document()
        source_sha256 = hashlib.sha256(original).hexdigest()
        if source_sha256 != reference["source_sha256"]:
            raise GovernanceConflictError(
                "The approved draft is based on an older knowledge-base file; re-index and create a fresh draft."
            )
        draft_data = self._render_draft(original, version, content, effective_date)
        draft_sha256 = hashlib.sha256(draft_data).hexdigest()
        draft_path = self.draft_blob_path(version)
        await self.blob.upload(draft_path, draft_data, draft_sha256, DOCX_CONTENT_TYPE)
        return {
            "document_code": self.document_code,
            "canonical_blob_path": self.canonical_blob_path,
            "draft_blob_path": draft_path,
            "source_sha256": source_sha256,
            "draft_sha256": draft_sha256,
            "version": version,
        }

    @staticmethod
    def _render_draft(original: bytes, version: str, content: dict[str, Any], effective_date: str) -> bytes:
        document = Document(io.BytesIO(original))
        document.add_page_break()
        document.add_heading("Approved Policy Amendments", level=1)
        document.add_heading(f"Proposed update {version}", level=2)
        document.add_paragraph("Status: DRAFT - not effective until human approval and publication.")
        document.add_paragraph(f"Effective date: {effective_date}")
        document.add_heading("Policy update", level=3)
        document.add_paragraph(str(content.get("policy_section") or ""))
        for title, key in (("SOP update", "sop_update"), ("Control update", "control_update"),
                           ("Rationale", "rationale")):
            value = str(content.get(key) or "").strip()
            if value:
                document.add_heading(title, level=3)
                document.add_paragraph(value)
        action_plan = content.get("action_plan") or []
        if action_plan:
            document.add_heading("Implementation action plan", level=3)
            for item in action_plan:
                task = str(item.get("task") or "").strip()
                if task:
                    owner = str(item.get("owner") or "Owner to be assigned").strip()
                    evidence = str(item.get("evidence") or "Evidence not specified").strip()
                    document.add_paragraph(f"{task} - Owner: {owner}; evidence: {evidence}", style="List Bullet")
        sources = content.get("sources") or []
        if sources:
            document.add_heading("Regulatory sources", level=3)
            for source in sources:
                citation = source.get("citation") or source.get("document") or "Source not specified"
                document.add_paragraph(str(citation), style="List Bullet")

        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    async def download_draft(self, reference: dict[str, Any]) -> bytes:
        self._validate_reference(reference)
        data = await self.blob.download(reference["draft_blob_path"], max_bytes=MAX_KNOWLEDGE_BASE_BYTES)
        if hashlib.sha256(data).hexdigest() != reference["draft_sha256"]:
            raise GovernanceConflictError("The staged knowledge-base draft changed after review")
        return data

    async def replace_with_draft(self, reference: dict[str, Any], archive_version: str = "legacy") -> bytes:
        self._validate_reference(reference)
        original = await self.download_document()
        original_sha256 = hashlib.sha256(original).hexdigest()
        if original_sha256 != reference["source_sha256"]:
            raise GovernanceConflictError(
                "The approved draft is based on an older knowledge-base file; re-index and create a fresh draft."
            )
        draft = await self.download_draft(reference)
        archive_path = self.archive_blob_path(archive_version)
        try:
            archived = await self.blob.download(archive_path, max_bytes=MAX_KNOWLEDGE_BASE_BYTES)
        except BlobNotFoundError:
            await self.blob.upload(archive_path, original, original_sha256, DOCX_CONTENT_TYPE)
        else:
            if hashlib.sha256(archived).hexdigest() != original_sha256:
                raise GovernanceConflictError(
                    f"Archive path for the previous knowledge-base version already contains different content: "
                    f"{archive_path}"
                )
        await self.blob.upload(
            self.canonical_blob_path,
            draft,
            reference["draft_sha256"],
            DOCX_CONTENT_TYPE,
        )
        return original

    async def restore_document(self, data: bytes) -> None:
        await self.blob.upload(
            self.canonical_blob_path,
            data,
            hashlib.sha256(data).hexdigest(),
            DOCX_CONTENT_TYPE,
        )

    def _validate_reference(self, reference: dict[str, Any]) -> None:
        version = str(reference.get("version") or "")
        allowed_draft_paths = {
            self.draft_blob_path(version),
            f"{self.settings.knowledge_base_blob_container}/drafts/"
            f"{PurePosixPath(self.filename).stem}-draft-{version}{PurePosixPath(self.filename).suffix}",
        } if re.fullmatch(r"v\d+\.\d+", version, re.IGNORECASE) else set()
        if (reference.get("document_code") != self.document_code
                or reference.get("canonical_blob_path") != self.canonical_blob_path
                or reference.get("draft_blob_path") not in allowed_draft_paths
                or not re.fullmatch(r"[a-f0-9]{64}", str(reference.get("source_sha256") or ""))
                or not re.fullmatch(r"[a-f0-9]{64}", str(reference.get("draft_sha256") or ""))):
            raise GovernanceValidationError("The knowledge-base file reference is invalid")
