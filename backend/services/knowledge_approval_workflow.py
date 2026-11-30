from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agents.knowledge_governance_agent import KnowledgeGovernanceAgent
from agents.review_factory import build_review_agent
from models.knowledge_version import KnowledgeVersion
from models.review_request import ReviewRequest
from repositories.version_repository import VersionRepository
from services.blob_storage import BlobStorageService
from services.governance_exceptions import (
    GovernanceConflictError,
    GovernanceNotFoundError,
    GovernanceServiceUnavailableError,
    GovernanceValidationError,
)
from services.knowledge_base_document_service import DOCX_CONTENT_TYPE, KnowledgeBaseDocumentService
from services.notification_service import NotificationEvent
from services.review_entities import content_hash, get_spec, to_jsonable
from services.review_exceptions import EntityNotFoundError, PermissionDeniedError
from services.review_workflow import Actor, EntityType, ReviewAction, ReviewStatus
from services.version_service import VersionService
from settings import Settings

log = logging.getLogger("aerocomply.knowledge.approval")

AGENT5_DRAFT_STAGE = "AGENT5_POLICY_DRAFT"
FINAL_KB_REVIEW_STAGE = "COMPANY_KB_FINAL_REVIEW"


class KnowledgeApprovalWorkflow:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings

    async def process_approved_review(self, review_id: int, approved_by: str, remarks: str | None = None):
        review = await self.session.get(ReviewRequest, review_id)
        if (review is None or review.entity_type != EntityType.KNOWLEDGE_VERSION.value
                or review.review_status != ReviewStatus.APPROVED.value):
            return None

        version = await self.session.get(KnowledgeVersion, review.entity_id)
        if version is None:
            raise GovernanceNotFoundError(f"Knowledge version {review.entity_id} was not found")
        stage = ((version.content or {}).get("workflow") or {}).get("stage")
        await self.session.commit()

        if stage == AGENT5_DRAFT_STAGE:
            return await self._queue_company_kb_review(review_id, approved_by)
        if stage == FINAL_KB_REVIEW_STAGE:
            return await self._schedule_company_kb_version(review_id, approved_by, remarks)
        return None

    async def retry_approved_reviews(self) -> None:
        rows = await self.session.execute(
            select(ReviewRequest.id)
            .where(
                ReviewRequest.entity_type == EntityType.KNOWLEDGE_VERSION.value,
                ReviewRequest.review_status == ReviewStatus.APPROVED.value,
            )
            .order_by(ReviewRequest.id)
            .limit(200)
        )
        review_ids = list(rows.scalars().all())
        await self.session.commit()
        for review_id in review_ids:
            review = await self.session.get(ReviewRequest, review_id)
            approved_by = review.decision_by if review else None
            if not approved_by:
                continue
            try:
                await self.process_approved_review(review_id, approved_by, review.decision_remarks)
            except Exception:
                log.exception("Approved knowledge workflow needs retry", extra={"review_id": review_id})

    async def _queue_company_kb_review(self, source_review_id: int, approved_by: str) -> dict[str, Any]:
        draft_reference = None
        review_agent = None
        try:
            async with self.session.begin():
                source_review = await self.session.scalar(
                    select(ReviewRequest).where(ReviewRequest.id == source_review_id).with_for_update()
                )
                if (source_review is None or source_review.review_status != ReviewStatus.APPROVED.value
                        or source_review.entity_type != EntityType.KNOWLEDGE_VERSION.value):
                    raise GovernanceConflictError("The Agent 5 policy draft is no longer approved")

                source_version = await self.session.get(KnowledgeVersion, source_review.entity_id)
                if source_version is None:
                    raise GovernanceNotFoundError("The approved Agent 5 policy draft was not found")
                source_workflow = (source_version.content or {}).get("workflow") or {}
                if source_workflow.get("stage") != AGENT5_DRAFT_STAGE:
                    return None

                versions = VersionRepository(self.session)
                existing_versions = await versions.list_for_entity(source_version.entity_type, source_version.entity_id)
                final_version = next(
                    (
                        item for item in existing_versions
                        if ((item.content or {}).get("workflow") or {}).get("source_review_id") == source_review_id
                        and ((item.content or {}).get("workflow") or {}).get("stage") == FINAL_KB_REVIEW_STAGE
                    ),
                    None,
                )
                if final_version is not None:
                    existing_review = await self.session.scalar(
                        select(ReviewRequest)
                        .where(
                            ReviewRequest.entity_type == EntityType.KNOWLEDGE_VERSION.value,
                            ReviewRequest.entity_id == final_version.id,
                        )
                        .order_by(ReviewRequest.id.desc())
                    )
                    return self._queued_result(final_version, existing_review)

                version_number = self._next_version(existing_versions[0].version_number if existing_versions else None)
                effective_date = max(source_version.effective_date or date.today(), date.today() + timedelta(days=1))
                if source_version.expiry_date and source_version.expiry_date < effective_date:
                    raise GovernanceValidationError(
                        "The source policy expires before the next available effective date; update its dates "
                        "and submit a fresh Agent 5 draft."
                    )

                content = dict(source_version.content or {})
                content["workflow"] = {
                    **source_workflow,
                    "stage": FINAL_KB_REVIEW_STAGE,
                    "source_version_id": source_version.id,
                    "source_review_id": source_review_id,
                    "first_approved_by": approved_by,
                }
                document = KnowledgeBaseDocumentService(BlobStorageService(self.settings), self.settings)
                draft_reference = await document.create_draft(
                    version_number, content, effective_date.isoformat(),
                )
                content["knowledge_base_document"] = draft_reference

                next_version = await VersionService(self.session, versions).create(
                    entity_type=source_version.entity_type,
                    entity_id=source_version.entity_id,
                    version=version_number,
                    status="DRAFT",
                    effective_date=effective_date,
                    expiry_date=source_version.expiry_date,
                    previous_version_id=source_version.id,
                    approved_review_id=None,
                    content=content,
                    search_text=source_version.search_text,
                )
                review_agent = build_review_agent(self.session, self.settings)
                assigned_reviewer = self._different_reviewer(approved_by)
                next_review = await review_agent.reviews.create(
                    Actor.system(),
                    EntityType.KNOWLEDGE_VERSION,
                    next_version.id,
                    assigned_reviewer=assigned_reviewer,
                    submitted_by="AI:KnowledgeApprovalWorkflow",
                    notes=(
                        f"Second independent approval required for company KB version {version_number}. "
                        f"Effective date: {effective_date.isoformat()}."
                    ),
                )
        except Exception as exc:
            await self._remove_staged_blob(draft_reference)
            if isinstance(exc, (GovernanceConflictError, GovernanceNotFoundError, GovernanceValidationError)):
                raise
            log.exception("Could not stage the second company KB review", extra={"review_id": source_review_id})
            raise GovernanceServiceUnavailableError(
                "The first approval was recorded, but the editable company KB draft could not be queued. "
                "The governance scheduler will retry automatically."
            ) from exc
        if review_agent is not None:
            try:
                await review_agent.notifier.notify(NotificationEvent.REVIEW_CREATED, next_review)
            except Exception:
                log.exception("Company KB review was queued but its notification failed",
                              extra={"review_id": next_review.id})
        return {
            "automation_action": "COMPANY_KB_DRAFT_QUEUED",
            "next_version_id": next_version.id,
            "next_review_id": next_review.id,
            "effective_date": effective_date,
        }

    async def _schedule_company_kb_version(
        self, review_id: int, approved_by: str, remarks: str | None,
    ) -> dict[str, Any]:
        review = await self.session.get(ReviewRequest, review_id)
        if review is None:
            raise GovernanceNotFoundError(f"Review {review_id} was not found")
        version = await self.session.get(KnowledgeVersion, review.entity_id)
        if version is None:
            raise GovernanceNotFoundError(f"Knowledge version {review.entity_id} was not found")
        workflow = (version.content or {}).get("workflow") or {}
        if workflow.get("stage") != FINAL_KB_REVIEW_STAGE:
            return None
        if version.version_status == "PUBLISHED":
            return {
                "automation_action": "COMPANY_KB_PUBLISHED",
                "effective_date": version.effective_date,
            }
        if version.version_status == "APPROVED":
            return {
                "automation_action": "COMPANY_KB_SCHEDULED",
                "effective_date": version.effective_date,
            }

        published, action = await KnowledgeGovernanceAgent(self.session, self.settings).publish(
            version.id, approved_by, remarks or "Second approval recorded; scheduled for its effective date.",
        )
        return {
            "automation_action": (
                "COMPANY_KB_PUBLISHED" if action == "PUBLISHED" else "COMPANY_KB_SCHEDULED"
            ),
            "next_version_id": published.id,
            "effective_date": published.effective_date,
        }

    async def edit_company_kb_draft(self, version_id: int, review_id: int, actor: Actor, update) -> dict[str, Any]:
        if not actor.can_submit:
            raise PermissionDeniedError("This role may not edit and resubmit a company KB draft")
        document = KnowledgeBaseDocumentService(BlobStorageService(self.settings), self.settings)
        old_reference = None
        old_draft = None
        new_reference = None
        try:
            async with self.session.begin():
                review = await self.session.scalar(
                    select(ReviewRequest).where(ReviewRequest.id == review_id).with_for_update()
                )
                if (review is None or review.entity_type != EntityType.KNOWLEDGE_VERSION.value
                        or review.entity_id != version_id):
                    raise GovernanceNotFoundError("The company KB review does not match this draft")
                if review.review_status not in {ReviewStatus.PENDING.value, ReviewStatus.REWORK_REQUIRED.value}:
                    raise GovernanceConflictError("Only a pending or rework-required company KB draft can be edited")

                version = await self.session.get(KnowledgeVersion, version_id)
                if version is None:
                    raise GovernanceNotFoundError(f"Knowledge version {version_id} was not found")
                content = dict(version.content or {})
                workflow = content.get("workflow") or {}
                if workflow.get("stage") != FINAL_KB_REVIEW_STAGE:
                    raise GovernanceConflictError("Only the second-stage company KB draft is editable here")
                if update.effective_date <= date.today():
                    raise GovernanceValidationError("Choose a future effective date for the scheduled KB version")
                if version.expiry_date and version.expiry_date < update.effective_date:
                    raise GovernanceValidationError("expiry_date cannot be before effective_date")

                old_reference = dict(content.get("knowledge_base_document") or {})
                old_draft = await document.download_draft(old_reference)
                normalized = {
                    "policy_section": update.policy_section,
                    "sop_update": update.sop_update,
                    "control_update": update.control_update,
                    "action_plan": [item.model_dump() for item in update.action_plan],
                    "rationale": update.rationale,
                }
                from services.policy_drafting_service import PolicyDraftingService

                normalized = PolicyDraftingService.validate(normalized)
                content.update(normalized)
                new_reference = await document.update_draft(
                    version.version_number, content, update.effective_date.isoformat(), old_reference,
                )
                content["knowledge_base_document"] = new_reference
                version.content = content
                version.effective_date = update.effective_date
                version.search_text = " ".join(
                    str(content.get(key) or "")
                    for key in ("policy_title", "policy_section", "sop_update", "control_update", "regulatory_citation")
                )
                await self.session.flush()

                review_agent = build_review_agent(self.session, self.settings)
                state = await review_agent.entities.fetch(get_spec(EntityType.KNOWLEDGE_VERSION), version_id)
                if state is None:
                    raise EntityNotFoundError(f"Knowledge version {version_id} no longer exists")
                previous_hash = review.snapshot_hash
                if review.review_status == ReviewStatus.PENDING.value:
                    review.snapshot = to_jsonable(state.snapshot)
                    review.snapshot_hash = state.hash
                    review.title = get_spec(EntityType.KNOWLEDGE_VERSION).title(state.content)[:500]
                    review.version += 1
                await review_agent.audit.record(
                    review.id,
                    ReviewAction.DRAFT_UPDATED,
                    actor.user_id,
                    from_status=review.review_status,
                    to_status=review.review_status,
                    details={
                        "version_id": version_id,
                        "previous_snapshot_hash": previous_hash,
                        "snapshot_hash": content_hash(state.content) if review.review_status == ReviewStatus.REWORK_REQUIRED.value
                        else review.snapshot_hash,
                    },
                )
            if old_reference and new_reference and old_reference["draft_blob_path"] != new_reference["draft_blob_path"]:
                try:
                    await BlobStorageService(self.settings).delete(old_reference["draft_blob_path"])
                except Exception:
                    log.exception(
                        "Could not remove the superseded company KB draft file",
                        extra={"blob_path": old_reference["draft_blob_path"]},
                    )
            return {
                "version_id": version_id,
                "review_id": review_id,
                "review_status": review.review_status,
                "effective_date": version.effective_date,
                "snapshot": review.snapshot,
                "draft_blob_path": new_reference["draft_blob_path"],
            }
        except Exception:
            await self.session.rollback()
            await self._restore_staged_blob(old_reference, old_draft, new_reference)
            raise

    async def _restore_staged_blob(
        self, old_reference: dict[str, Any] | None, old_draft: bytes | None,
        new_reference: dict[str, Any] | None,
    ) -> None:
        if not old_reference or old_draft is None or not new_reference:
            return
        blob = BlobStorageService(self.settings)
        old_path = old_reference["draft_blob_path"]
        new_path = new_reference["draft_blob_path"]
        try:
            if old_path != new_path:
                await blob.delete(new_path)
            await blob.upload(old_path, old_draft, hashlib.sha256(old_draft).hexdigest(), DOCX_CONTENT_TYPE)
        except Exception as exc:
            log.exception("Could not restore a company KB draft after an edit failure", extra={"blob_path": old_path})
            raise GovernanceServiceUnavailableError(
                "The draft edit failed and its previous DOCX could not be restored; contact an administrator."
            ) from exc

    async def _remove_staged_blob(self, reference: dict[str, str] | None) -> None:
        if not reference:
            return
        try:
            await BlobStorageService(self.settings).delete(reference["draft_blob_path"])
        except Exception:
            log.exception("Could not remove an unlinked company KB draft", extra={"blob_path": reference["draft_blob_path"]})

    def _different_reviewer(self, first_reviewer: str) -> str | None:
        reviewers = sorted({
            name.strip() for name in self.settings.review_reviewer_pool.split(",")
            if name.strip() and name.strip() != first_reviewer
        })
        return reviewers[0] if reviewers else None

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

    @staticmethod
    def _queued_result(version: KnowledgeVersion, review: ReviewRequest | None) -> dict[str, Any]:
        return {
            "automation_action": "COMPANY_KB_DRAFT_EXISTS",
            "next_version_id": version.id,
            "next_review_id": review.id if review else None,
            "effective_date": version.effective_date,
        }
