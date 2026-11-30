from __future__ import annotations

import hashlib
import json
import logging
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import ComplianceObligation, EnterpriseChunk, EnterpriseDocument, RegulatoryDocument
from models.compliance_gap import ComplianceGapAssessment
from models.policy_mapping import ObligationMapping
from repositories.version_repository import VersionRepository
from schemas.policy_drafting_schemas import PolicyDraftRequest
from services.blob_storage import BlobStorageService
from services.effective_date_service import EffectiveDateService
from services.governance_exceptions import GovernanceServiceUnavailableError, GovernanceValidationError
from services.knowledge_base_document_service import KnowledgeBaseDocumentService
from services.policy_drafting_service import PolicyDraftingService
from settings import Settings

log = logging.getLogger("aerocomply.policy_drafting")


class PolicyDraftRequestError(Exception):
    def __init__(self, status_code: int, code: str, message: str, candidates: list[str] | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.candidates = candidates or []


class PolicyDraftingAgent:
    def __init__(self, session: AsyncSession, settings: Settings, generator: PolicyDraftingService):
        self.session = session
        self.settings = settings
        self.generator = generator

    async def generate(self, document_id: int, request: PolicyDraftRequest) -> dict:
        EffectiveDateService.validate(request.effective_date, request.expiry_date)
        context = await self._load_context(
            document_id, request.obligation_id, request.policy_doc_code, request.new_policy_section,
        )
        await self.session.commit()

        draft = await self.generator.generate(context["evidence"])

        current = await self._load_context(
            document_id, request.obligation_id, context["policy_doc_code"], request.new_policy_section,
        )
        if current["fingerprint"] != context["fingerprint"]:
            raise PolicyDraftRequestError(
                409, "source_changed", "The mapped policy or compliance finding changed while the draft was generated.",
            )

        policy_document = await self.session.scalar(
            select(EnterpriseDocument)
            .where(EnterpriseDocument.id == context["policy_id"], EnterpriseDocument.status == "ACTIVE")
            .with_for_update()
        )
        if policy_document is None:
            raise PolicyDraftRequestError(409, "policy_unavailable", "The mapped policy is no longer active.")

        versions = VersionRepository(self.session)
        previous = await versions.list_for_entity("POLICY", policy_document.id)
        latest = previous[0] if previous else None
        version_number = self._next_version(latest.version_number if latest else None)
        content = {
            "policy_title": policy_document.title,
            "policy_doc_code": policy_document.doc_code,
            "policy_section": draft.policy_section,
            "new_policy_section": context["new_policy_section"],
            "sop_update": draft.sop_update,
            "control_update": draft.control_update,
            "action_plan": draft.action_plan,
            "rationale": draft.rationale,
            "sources": context["sources"],
            "source_document_id": document_id,
            "obligation_id": request.obligation_id,
            "clause_ref": context["obligation"].clause_ref,
            "regulator": context["regulatory_document"].regulator,
            "regulatory_document": context["regulatory_document"].title,
            "regulatory_citation": context["obligation"].citation,
            "gap": context["gap"],
            "generation": {
                "model": draft.model,
                "prompt_tokens": draft.prompt_tokens,
                "completion_tokens": draft.completion_tokens,
                "source_fingerprint": context["fingerprint"],
            },
            "workflow": {
                "stage": "AGENT5_POLICY_DRAFT",
                "base_version_number": latest.version_number if latest else "legacy",
                "new_policy_section": context["new_policy_section"],
            },
        }
        try:
            knowledge_base = KnowledgeBaseDocumentService(BlobStorageService(self.settings), self.settings)
            content["knowledge_base_document"] = await knowledge_base.create_draft(
                version_number, content, request.effective_date.isoformat(),
            )
        except Exception as exc:
            log.error("Failed to stage the knowledge-base DOCX draft",
                      extra={"version": version_number, "error_type": type(exc).__name__})
            raise GovernanceServiceUnavailableError(
                f"Could not create the knowledge-base DOCX draft: {type(exc).__name__}"
            ) from exc
        search_text = " ".join(
            str(content.get(key) or "")
            for key in ("policy_title", "policy_section", "sop_update", "control_update", "regulatory_citation")
        )

        from agents.knowledge_governance_agent import KnowledgeGovernanceAgent

        try:
            version = await KnowledgeGovernanceAgent(self.session, self.settings).create_version(
                entity_type="POLICY",
                entity_id=policy_document.id,
                version=version_number,
                status="DRAFT",
                effective_date=request.effective_date,
                expiry_date=request.expiry_date,
                previous_version_id=latest.id if latest else None,
                approved_review_id=None,
                content=content,
                search_text=search_text,
            )
        except Exception:
            try:
                await BlobStorageService(self.settings).delete(content["knowledge_base_document"]["draft_blob_path"])
            except Exception as cleanup_error:
                log.error("Could not clean up an unlinked knowledge-base DOCX draft",
                          extra={"version": version_number, "error_type": type(cleanup_error).__name__})
            raise
        return {
            "version_id": version.id,
            "version": version.version_number,
            "version_status": version.version_status,
            "policy_doc_code": policy_document.doc_code,
            "policy_title": policy_document.title,
            "source_document_id": document_id,
            "obligation_id": request.obligation_id,
            "clause_ref": context["obligation"].clause_ref,
            "effective_date": version.effective_date,
            "content": content,
            "sources": context["sources"],
            "next_steps": [
                f"Submit knowledge version {version.id} for Agent 6 review as KNOWLEDGE_VERSION.",
                "The first approval creates an editable company KB draft for a second, independent Agent 6 review.",
                "After the second approval, Agent 7 publishes the version on its scheduled effective date.",
            ],
        }

    async def _load_context(
        self,
        document_id: int,
        obligation_id: int,
        policy_doc_code: str | None,
        new_policy_section: bool = False,
    ) -> dict:
        regulatory_document = await self.session.get(RegulatoryDocument, document_id)
        obligation = await self.session.get(ComplianceObligation, obligation_id)
        if regulatory_document is None or obligation is None or obligation.document_id != document_id:
            raise PolicyDraftRequestError(404, "obligation_not_found", "The obligation is not part of this document.")
        if (regulatory_document.status or "").upper() in {"MISSING", "HEALING"}:
            raise PolicyDraftRequestError(409, "document_not_ready", "Restore the regulatory document before drafting.")
        if not new_policy_section and obligation.mapping_status not in {"MAPPED", "NEEDS_REVIEW"}:
            raise PolicyDraftRequestError(409, "mapping_pending", "Map the obligation to a policy before drafting.")

        gap = await self.session.scalar(
            select(ComplianceGapAssessment).where(ComplianceGapAssessment.obligation_id == obligation_id)
        )
        if gap is None:
            raise PolicyDraftRequestError(409, "gap_not_assessed", "Run Agent 4 gap analysis before drafting.")
        if (gap.gap_type or "").strip().casefold() in {"no gap", "compliant"}:
            raise PolicyDraftRequestError(409, "no_policy_change_needed", "The obligation has no identified policy gap.")

        if new_policy_section:
            if not policy_doc_code:
                raise PolicyDraftRequestError(
                    422, "policy_required", "Choose an active company policy for the new section.",
                )
            policy_document = await self.session.scalar(
                select(EnterpriseDocument).where(
                    EnterpriseDocument.doc_code == policy_doc_code,
                    EnterpriseDocument.doc_type == "POLICY",
                    EnterpriseDocument.status == "ACTIVE",
                )
            )
            if policy_document is None:
                raise PolicyDraftRequestError(404, "policy_unavailable", "The selected active policy was not found.")
            if policy_document.title.strip().casefold().startswith("demo only"):
                raise PolicyDraftRequestError(
                    422, "demo_policy_not_allowed", "Choose a company policy, not a demo-only policy.",
                )
            section_rows = (
                await self.session.execute(
                    select(EnterpriseChunk.section_ref, EnterpriseChunk.heading)
                    .where(EnterpriseChunk.document_id == policy_document.id)
                    .order_by(EnterpriseChunk.chunk_index)
                )
            ).all()
            existing_sections = [
                {"section_ref": row.section_ref, "heading": row.heading}
                for row in section_rows
                if row.section_ref or row.heading
            ]
            if not existing_sections:
                raise PolicyDraftRequestError(409, "policy_sections_missing", "The selected policy has no indexed sections.")
            policy_sections = []
            mapping_ids = []
            policy_evidence = {
                "doc_code": policy_document.doc_code,
                "title": policy_document.title,
                "source_sha256": policy_document.sha256_hash,
                "new_section": True,
                "existing_sections": existing_sections,
            }
            sources = [{
                "regulator": regulatory_document.regulator,
                "document": regulatory_document.title,
                "clause_ref": obligation.clause_ref,
                "citation": obligation.citation,
                "policy_doc_code": policy_document.doc_code,
                "policy_title": policy_document.title,
                "sections": [],
                "new_section": True,
            }]
        else:
            mappings = ObligationMapping
            chunks = (
                await self.session.execute(
                    select(mappings, EnterpriseChunk, EnterpriseDocument)
                    .join(EnterpriseChunk, EnterpriseChunk.id == mappings.target_id)
                    .join(EnterpriseDocument, EnterpriseDocument.id == EnterpriseChunk.document_id)
                    .where(
                        mappings.obligation_id == obligation_id,
                        mappings.target_type == "POLICY_SECTION",
                        func.coalesce(mappings.review_status, "PROPOSED") != "REJECTED",
                        mappings.link_type != "CONTEXTUAL",
                        EnterpriseDocument.status == "ACTIVE",
                    )
                    .order_by(mappings.relevance_score.desc(), mappings.id)
                )
            ).all()
            if not chunks:
                raise PolicyDraftRequestError(409, "policy_mapping_missing", "No active mapped policy section is available.")

            policy_codes = list(dict.fromkeys(row[2].doc_code for row in chunks))
            if policy_doc_code:
                chunks = [row for row in chunks if row[2].doc_code == policy_doc_code]
                if not chunks:
                    raise PolicyDraftRequestError(
                        404, "policy_not_mapped", "The selected policy is not mapped to this obligation.",
                    )
            elif len(policy_codes) > 1:
                raise PolicyDraftRequestError(
                    409, "policy_selection_required", "Choose one of the mapped policy documents.", policy_codes,
                )

            mapping, _, policy_document = chunks[0]
            selected_chunks = [row for row in chunks if row[2].id == policy_document.id][:5]
            policy_sections = [{
                "section_ref": chunk.section_ref,
                "heading": chunk.heading,
                "current_text": chunk.content[:6000],
                "mapped_provision": mapped.current_provision or "",
                "relevance": float(mapped.relevance_score),
            } for mapped, chunk, _ in selected_chunks]
            mapping_ids = [item[0].id for item in selected_chunks]
            policy_evidence = {
                "doc_code": policy_document.doc_code,
                "title": policy_document.title,
                "sections": policy_sections,
                "new_section": False,
            }
            sources = [{
                "regulator": regulatory_document.regulator,
                "document": regulatory_document.title,
                "clause_ref": obligation.clause_ref,
                "citation": obligation.citation,
                "policy_doc_code": policy_document.doc_code,
                "policy_title": policy_document.title,
                "sections": [section["section_ref"] for section in policy_sections],
                "mapping_id": mapping.id,
            }]

        gap_evidence = {
            "gap_type": gap.gap_type,
            "risk_rating": gap.risk_rating,
            "coverage_score": float(gap.coverage_score),
            "observation": gap.observation or "",
            "recommendation": gap.recommendation or "",
        }
        evidence = {
            "regulator": regulatory_document.regulator,
            "regulatory_document": regulatory_document.title,
            "clause_ref": obligation.clause_ref,
            "obligation": obligation.obligation_text,
            "citation": obligation.citation,
            "owner_function": obligation.owner_function,
            "severity": obligation.severity,
            "gap": gap_evidence,
            "policy": policy_evidence,
        }
        canonical = json.dumps({
            "evidence": evidence,
            "mapping_ids": mapping_ids,
            "policy_id": policy_document.id,
            "new_policy_section": new_policy_section,
        }, ensure_ascii=True, sort_keys=True, default=str)
        fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return {
            "evidence": evidence,
            "fingerprint": fingerprint,
            "policy_doc_code": policy_document.doc_code,
            "policy_id": policy_document.id,
            "new_policy_section": new_policy_section,
            "obligation": obligation,
            "regulatory_document": regulatory_document,
            "gap": gap_evidence,
            "sources": sources,
        }

    @staticmethod
    def _next_version(previous: str | None) -> str:
        if previous is None:
            return "v1.0"
        match = re.fullmatch(r"v?(\d+)\.(\d+)", previous.strip(), re.IGNORECASE)
        if not match:
            raise GovernanceValidationError(
                f"Cannot determine the next policy version from {previous!r}; use a numeric vMajor.Minor version."
            )
        return f"v{match.group(1)}.{int(match.group(2)) + 1}"
