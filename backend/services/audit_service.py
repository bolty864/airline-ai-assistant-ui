"""Approval audit trail: append-only and hash-chained per review (tamper-evident)."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime
from typing import Any

from models.approval_audit import ApprovalAuditLog
from repositories.approval_audit_repository import ApprovalAuditRepository
from repositories.review_repository import ReviewRepository
from services.review_entities import to_jsonable
from services.review_workflow import ReviewAction, utcnow

log = logging.getLogger("aerocomply.review.audit")

GENESIS_HASH = "0" * 64


def compute_entry_hash(prev_hash: str, review_id: int, action: str, performed_by: str, remarks: str | None,
                       from_status: str | None, to_status: str | None, created_at: datetime,
                       details: dict[str, Any]) -> str:
    payload = json.dumps(
        [prev_hash, review_id, action, performed_by, remarks or "", from_status or "", to_status or "",
         created_at.isoformat(), details], sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditService:
    def __init__(self, audit: ApprovalAuditRepository, reviews: ReviewRepository):
        self.audit = audit
        self.reviews = reviews

    async def record(self, review_id: int, action: ReviewAction, performed_by: str, *, remarks: str | None = None,
                     from_status: str | None = None, to_status: str | None = None,
                     details: dict[str, Any] | None = None) -> ApprovalAuditLog:
        """Append one entry. The review row is locked first so two writers cannot fork the hash chain."""
        await self.reviews.lock(review_id)
        last = await self.audit.last_for_review(review_id)
        prev_hash = last.entry_hash if last else GENESIS_HASH
        created_at = utcnow()
        safe_details = to_jsonable(details or {})
        entry = ApprovalAuditLog(
            review_request_id=review_id, action=action.value, performed_by=performed_by, remarks=remarks,
            created_at=created_at, from_status=from_status, to_status=to_status, details=safe_details,
            prev_hash=prev_hash,
            entry_hash=compute_entry_hash(prev_hash, review_id, action.value, performed_by, remarks, from_status,
                                          to_status, created_at, safe_details))
        await self.audit.add(entry)
        log.info("approval audit", extra={"review_id": review_id, "action": action.value,
                                          "performed_by": performed_by, "from_status": from_status,
                                          "to_status": to_status})
        return entry

    async def trail(self, review_id: int) -> list[ApprovalAuditLog]:
        return await self.audit.list_for_review(review_id)

    async def verify(self, review_id: int) -> tuple[bool, int | None, int]:
        """(chain intact, id of the first broken entry, entries checked)."""
        entries = await self.audit.list_for_review(review_id)
        prev = GENESIS_HASH
        for e in entries:
            expected = compute_entry_hash(prev, e.review_request_id, e.action, e.performed_by, e.remarks,
                                          e.from_status, e.to_status, e.created_at, e.details or {})
            if e.prev_hash != prev or e.entry_hash != expected:
                log.error("approval audit chain broken", extra={"review_id": review_id, "entry_id": e.id})
                return False, e.id, len(entries)
            prev = e.entry_hash
        return True, None, len(entries)
