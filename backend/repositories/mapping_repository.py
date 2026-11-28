"""Reads Agent 3's output (obligation_mappings) together with the policy text, control and system details."""
from __future__ import annotations

from sqlalchemy import and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models import Control, EnterpriseChunk, EnterpriseDocument, ObligationMapping, System
from services.gap_types import AssetView


class MappingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def load_for_obligations(self, obligation_ids: list[int]) -> dict[int, list[AssetView]]:
        """Usable mappings per obligation, best relevance first.

        Left out on purpose:
          * REJECTED mappings (a compliance officer said they are wrong)
          * CONTEXTUAL links (related but not impacted)
          * targets that no longer exist or are archived (retired control, superseded policy)
        """
        if not obligation_ids:
            return {}
        m = ObligationMapping
        stmt = (
            select(m, Control, System, EnterpriseChunk, EnterpriseDocument)
            .select_from(m)
            .outerjoin(Control, and_(m.target_type == "CONTROL", Control.id == m.target_id, Control.status == "ACTIVE"))
            .outerjoin(System, and_(m.target_type == "SYSTEM", System.id == m.target_id, System.status == "ACTIVE"))
            .outerjoin(EnterpriseChunk, and_(m.target_type == "POLICY_SECTION", EnterpriseChunk.id == m.target_id))
            .outerjoin(EnterpriseDocument, and_(EnterpriseDocument.id == EnterpriseChunk.document_id,
                                                EnterpriseDocument.status == "ACTIVE"))
            .where(m.obligation_id.in_(obligation_ids),
                   func.coalesce(m.review_status, "PROPOSED") != "REJECTED",
                   m.link_type != "CONTEXTUAL")
            .order_by(m.obligation_id, m.relevance_score.desc(), m.id)
        )
        out: dict[int, list[AssetView]] = {}
        for mapping, ctrl, system, chunk, edoc in (await self.session.execute(stmt)).all():
            base = dict(mapping_id=mapping.id, target_type=mapping.target_type, code=mapping.target_code,
                        link_type=mapping.link_type, relevance=float(mapping.relevance_score),
                        review_status=mapping.review_status or "PROPOSED")
            if mapping.target_type == "CONTROL" and ctrl is not None:
                asset = AssetView(
                    name=ctrl.name, description=ctrl.description or "", control_type=ctrl.control_type,
                    frequency=ctrl.frequency, owner_function=ctrl.owner_function,
                    automation_level=(ctrl.automation_level or "").upper() or None,
                    evidence_source=ctrl.evidence_source, last_evidence_at=ctrl.last_evidence_at,
                    test_result=(ctrl.test_result or "").upper() or None, doc_code=ctrl.policy_doc_code,
                    **{**base, "code": ctrl.control_code},
                )
            elif mapping.target_type == "SYSTEM" and system is not None:
                asset = AssetView(name=system.name, description=system.description or "",
                                  data_categories=list(system.data_categories or []), owner_function=system.owner_function,
                                  criticality=(system.criticality or "").upper() or None,
                                  **{**base, "code": system.system_code})
            elif mapping.target_type == "POLICY_SECTION" and chunk is not None and edoc is not None:
                asset = AssetView(
                    name=f"{edoc.title} ({edoc.version_tag})", doc_code=edoc.doc_code, section_ref=chunk.section_ref,
                    heading=chunk.heading, text=chunk.content, current_provision=mapping.current_provision, **base,
                )
            else:
                continue
            out.setdefault(mapping.obligation_id, []).append(asset)
        return out

    async def enterprise_stats(self) -> tuple[int, int]:
        """(active controls, active policy documents). Both zero means Agent 3's repository was never indexed."""
        controls = (await self.session.execute(
            select(func.count()).select_from(Control).where(Control.status == "ACTIVE"))).scalar_one()
        policies = (await self.session.execute(
            select(func.count()).select_from(EnterpriseDocument).where(EnterpriseDocument.status == "ACTIVE"))).scalar_one()
        return int(controls), int(policies)

    # ------------------------------------------------------------------ lookups by code (Agent 5)
    async def controls_by_codes(self, codes: list[str]) -> dict[str, AssetView]:
        """Active controls only: a retired control is no longer affected by anything."""
        if not codes:
            return {}
        rows = (await self.session.execute(
            select(Control).where(Control.control_code.in_(codes), Control.status == "ACTIVE"))).scalars().all()
        return {c.control_code: AssetView(
            mapping_id=0, target_type="CONTROL", code=c.control_code, name=c.name, description=c.description or "",
            control_type=c.control_type, frequency=c.frequency, owner_function=c.owner_function,
            automation_level=(c.automation_level or "").upper() or None, evidence_source=c.evidence_source,
            test_result=(c.test_result or "").upper() or None, doc_code=c.policy_doc_code) for c in rows}

    async def systems_by_codes(self, codes: list[str]) -> dict[str, AssetView]:
        if not codes:
            return {}
        rows = (await self.session.execute(
            select(System).where(System.system_code.in_(codes), System.status == "ACTIVE"))).scalars().all()
        return {s.system_code: AssetView(
            mapping_id=0, target_type="SYSTEM", code=s.system_code, name=s.name, description=s.description or "",
            data_categories=list(s.data_categories or []), owner_function=s.owner_function,
            criticality=(s.criticality or "").upper() or None) for s in rows}

    async def linked_system_codes(self, control_codes: list[str]) -> dict[str, list[str]]:
        """control_code -> codes of the systems it runs on (control_system_links)."""
        if not control_codes:
            return {}
        rows = await self.session.execute(text(
            "SELECT c.control_code, s.system_code FROM control_system_links l "
            "JOIN controls c ON c.id = l.control_id JOIN systems s ON s.id = l.system_id "
            "WHERE c.control_code = ANY(:codes) AND s.status = 'ACTIVE' ORDER BY c.control_code, s.system_code"),
            {"codes": list(control_codes)})
        out: dict[str, list[str]] = {}
        for control, system in rows.all():
            out.setdefault(control, []).append(system)
        return out
