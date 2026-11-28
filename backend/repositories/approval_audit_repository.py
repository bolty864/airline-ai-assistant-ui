"""Named ApprovalAuditRepository (not AuditRepository): `repositories.AuditRepository` already belongs to the
Agent 1-5 audit log (agent_audit_logs)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.approval_audit import ApprovalAuditLog


class ApprovalAuditRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, entry: ApprovalAuditLog) -> ApprovalAuditLog:
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def last_for_review(self, review_id: int) -> ApprovalAuditLog | None:
        stmt = (select(ApprovalAuditLog).where(ApprovalAuditLog.review_request_id == review_id)
                .order_by(ApprovalAuditLog.id.desc()).limit(1))
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_review(self, review_id: int) -> list[ApprovalAuditLog]:
        stmt = (select(ApprovalAuditLog).where(ApprovalAuditLog.review_request_id == review_id)
                .order_by(ApprovalAuditLog.id))
        return list((await self.session.execute(stmt)).scalars().all())
