from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import RegulationChangeImpact, RemediationTask


class RemediationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def sync_tasks(self, tasks_by_impact: dict[int, list[dict]]) -> int:
        """Make each impact's task list match the new plan WITHOUT touching tasks people already worked on.

        New tasks are inserted; existing ones (same impact + task_key) are refreshed but keep their status;
        OPEN tasks the plan no longer contains are removed. IN_PROGRESS / DONE tasks always stay.
        """
        written = 0
        for impact_id, rows in tasks_by_impact.items():
            if rows:
                stmt = insert(RemediationTask).values([{**r, "impact_id": impact_id} for r in rows])
                stmt = stmt.on_conflict_do_update(
                    index_elements=[RemediationTask.impact_id, RemediationTask.task_key],
                    set_={"task_name": stmt.excluded.task_name, "owner_team": stmt.excluded.owner_team,
                          "priority": stmt.excluded.priority, "due_days": stmt.excluded.due_days,
                          "detail": stmt.excluded.detail, "updated_at": func.now()})
                await self.session.execute(stmt)
                written += len(rows)
            keep = [r["task_key"] for r in rows]
            prune = delete(RemediationTask).where(RemediationTask.impact_id == impact_id, RemediationTask.status == "OPEN")
            if keep:
                prune = prune.where(RemediationTask.task_key.notin_(keep))
            await self.session.execute(prune)
        return written

    async def list_for_document(self, document_id: int, status: str | None = None, priority: str | None = None,
                                owner_team: str | None = None) -> list[tuple[RemediationTask, RegulationChangeImpact]]:
        stmt = (select(RemediationTask, RegulationChangeImpact)
                .join(RegulationChangeImpact, RegulationChangeImpact.id == RemediationTask.impact_id)
                .where(RegulationChangeImpact.document_id == document_id)
                .order_by(RegulationChangeImpact.risk_score.desc().nullslast(), RemediationTask.due_days, RemediationTask.id))
        if status:
            stmt = stmt.where(RemediationTask.status == status.upper())
        if priority:
            stmt = stmt.where(RemediationTask.priority == priority.upper())
        if owner_team:
            stmt = stmt.where(func.lower(RemediationTask.owner_team) == owner_team.lower())
        return [(t, i) for t, i in (await self.session.execute(stmt)).all()]
