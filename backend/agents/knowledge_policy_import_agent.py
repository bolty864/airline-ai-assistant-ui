from __future__ import annotations

import hashlib
import re
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import EnterpriseChunk, EnterpriseDocument
from repositories.version_repository import VersionRepository
from services.effective_date_service import EffectiveDateService
from services.governance_exceptions import GovernanceConflictError, GovernanceNotFoundError, GovernanceValidationError
from settings import Settings

MAX_POLICY_IMPORT_CHARS = 200_000


class KnowledgePolicyImportAgent:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings

    async def list_policies(self) -> list[dict]:
        rows = await self.session.execute(
            select(
                EnterpriseDocument.doc_code,
                EnterpriseDocument.title,
                EnterpriseDocument.version_tag,
                func.count(EnterpriseChunk.id).label("section_count"),
            )
            .join(EnterpriseChunk, EnterpriseChunk.document_id == EnterpriseDocument.id)
            .where(
                EnterpriseDocument.doc_type == "POLICY",
                EnterpriseDocument.status == "ACTIVE",
            )
            .group_by(
                EnterpriseDocument.id,
                EnterpriseDocument.doc_code,
                EnterpriseDocument.title,
                EnterpriseDocument.version_tag,
            )
            .order_by(EnterpriseDocument.doc_code)
        )
        return [
            {
                "doc_code": row.doc_code,
                "title": row.title,
                "version_tag": row.version_tag,
                "section_count": row.section_count,
            }
            for row in rows
        ]

    async def import_policy(
        self,
        doc_code: str,
        effective_date: date,
        expiry_date: date | None,
    ) -> dict:
        EffectiveDateService.validate(effective_date, expiry_date)
        document = await self.session.scalar(
            select(EnterpriseDocument)
            .where(
                EnterpriseDocument.doc_code == doc_code,
                EnterpriseDocument.doc_type == "POLICY",
                EnterpriseDocument.status == "ACTIVE",
            )
            .with_for_update()
        )
        if document is None:
            raise GovernanceNotFoundError(f"Active indexed policy {doc_code!r} was not found")

        chunks = (
            await self.session.scalars(
                select(EnterpriseChunk)
                .where(EnterpriseChunk.document_id == document.id)
                .order_by(EnterpriseChunk.chunk_index)
            )
        ).all()
        if not chunks:
            raise GovernanceConflictError("The indexed policy has no readable sections")

        sections = [
            {
                "section_ref": chunk.section_ref,
                "heading": chunk.heading,
                "text": chunk.content,
            }
            for chunk in chunks
        ]
        search_text = "\n\n".join(
            " ".join(str(value) for value in (section["section_ref"], section["heading"], section["text"]) if value)
            for section in sections
        )
        if len(search_text) > MAX_POLICY_IMPORT_CHARS:
            raise GovernanceValidationError(
                f"Policy text exceeds the {MAX_POLICY_IMPORT_CHARS}-character knowledge import limit"
            )

        fingerprint = hashlib.sha256(search_text.encode("utf-8")).hexdigest()
        versions = VersionRepository(self.session)
        previous_versions = await versions.list_for_entity("POLICY", document.id)
        latest = previous_versions[0] if previous_versions else None
        if latest and (latest.content or {}).get("source_fingerprint") == fingerprint:
            return self._response(latest, document, fingerprint, len(sections), already_imported=True)

        version_number = (
            self._next_version(latest.version_number)
            if latest else self._normalize_version(document.version_tag)
        )
        content = {
            "policy_title": document.title,
            "policy_doc_code": document.doc_code,
            "source_version": document.version_tag,
            "source_fingerprint": fingerprint,
            "sections": sections,
        }

        from agents.knowledge_governance_agent import KnowledgeGovernanceAgent

        version = await KnowledgeGovernanceAgent(self.session, self.settings).create_version(
            entity_type="POLICY",
            entity_id=document.id,
            version=version_number,
            status="DRAFT",
            effective_date=effective_date,
            expiry_date=expiry_date,
            previous_version_id=latest.id if latest else None,
            approved_review_id=None,
            content=content,
            search_text=search_text,
        )
        return self._response(version, document, fingerprint, len(sections), already_imported=False)

    @staticmethod
    def _next_version(previous: str | None) -> str:
        if not previous:
            return "v1.0"
        match = re.fullmatch(r"v?(\d+)(?:\.(\d+))?", previous.strip(), re.IGNORECASE)
        if not match:
            raise GovernanceValidationError(
                f"Cannot determine the next policy version from {previous!r}; use a numeric vMajor.Minor version."
            )
        major, minor = match.groups()
        if minor is None:
            return f"v{int(major) + 1}.0"
        return f"v{major}.{int(minor) + 1}"

    @staticmethod
    def _normalize_version(source_version: str | None) -> str:
        if not source_version:
            return "v1.0"
        match = re.fullmatch(r"v?(\d+)(?:\.(\d+))?", source_version.strip(), re.IGNORECASE)
        if not match:
            raise GovernanceValidationError(
                f"Cannot determine the policy version from {source_version!r}; use a numeric vMajor.Minor version."
            )
        major, minor = match.groups()
        return f"v{major}.{minor or '0'}"

    @staticmethod
    def _response(version, document, fingerprint: str, section_count: int, already_imported: bool) -> dict:
        return {
            "version": version,
            "source_doc_code": document.doc_code,
            "source_fingerprint": fingerprint,
            "section_count": section_count,
            "already_imported": already_imported,
            "content": version.content,
        }
