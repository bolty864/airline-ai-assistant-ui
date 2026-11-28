from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import AgentAuditLog


class AuditRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def log(self, event_type: str, doc_code: str, details: dict[str, Any] | None = None) -> AgentAuditLog:
        entry = AgentAuditLog(event_type=event_type, doc_code=doc_code, details=details or {})
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list(self, limit: int = 20, doc_code: str | None = None) -> list[AgentAuditLog]:
        stmt = select(AgentAuditLog).order_by(AgentAuditLog.id.desc()).limit(limit)
        if doc_code:
            stmt = stmt.where(AgentAuditLog.doc_code == doc_code)
        return list((await self.session.execute(stmt)).scalars().all())

    async def last_event(self, doc_code: str, event_types: list[str]) -> AgentAuditLog | None:
        result = await self.session.execute(
            select(AgentAuditLog)
            .where(AgentAuditLog.doc_code == doc_code, AgentAuditLog.event_type.in_(event_types))
            .order_by(AgentAuditLog.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()
