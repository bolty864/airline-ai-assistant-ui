from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.compliance_obligation import ComplianceObligation
from models.knowledge_embedding import KnowledgeEmbedding
from models.knowledge_version import KnowledgeVersion
from models.policy_mapping import EnterpriseChunk, EnterpriseDocument
from models.regulatory_document import RegulatoryDocument
from models.review_request import ReviewRequest


class KnowledgeRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def search_published(self, vector: list[float], limit: int, min_similarity: float,
                               entity_type: str | None = None):
        distance = KnowledgeEmbedding.embedding.cosine_distance(vector)
        stmt = (
            select(KnowledgeVersion, KnowledgeEmbedding, distance.label("distance"))
            .join(KnowledgeEmbedding, KnowledgeEmbedding.version_id == KnowledgeVersion.id)
            .join(ReviewRequest, ReviewRequest.id == KnowledgeVersion.approved_review_id)
            .where(
                KnowledgeVersion.version_status == "PUBLISHED",
                ReviewRequest.review_status.in_(("APPROVED", "PUBLISHED")),
                KnowledgeEmbedding.published.is_(True),
                KnowledgeVersion.effective_date.is_not(None),
                KnowledgeVersion.effective_date <= date.today(),
                (KnowledgeVersion.expiry_date.is_(None) | (KnowledgeVersion.expiry_date >= date.today())),
            )
            .order_by(distance)
            .limit(limit)
        )
        if entity_type:
            stmt = stmt.where(KnowledgeVersion.entity_type == entity_type.upper())
        rows = (await self.session.execute(stmt)).all()
        results = []
        for version, embedding, distance_value in rows:
            similarity = max(0.0, min(1.0, 1.0 - float(distance_value)))
            if similarity >= min_similarity:
                results.append({"version": version, "content": embedding.content, "score": similarity})
        return results

    async def search_enterprise(self, vector: list[float], limit: int, min_similarity: float,
                                entity_type: str | None = None):
        distance = EnterpriseChunk.embedding.cosine_distance(vector)
        stmt = (
            select(EnterpriseDocument, EnterpriseChunk, distance.label("distance"))
            .join(EnterpriseChunk, EnterpriseChunk.document_id == EnterpriseDocument.id)
            .where(EnterpriseDocument.status == "ACTIVE", EnterpriseChunk.embedding.is_not(None))
            .order_by(distance)
            .limit(limit)
        )
        if entity_type:
            requested_type = entity_type.upper()
            if requested_type in {"ENTERPRISE", "ENTERPRISE_POLICY"}:
                pass
            else:
                stmt = stmt.where(EnterpriseDocument.doc_type == requested_type)
        rows = (await self.session.execute(stmt)).all()
        results = []
        for document, chunk, distance_value in rows:
            similarity = max(0.0, min(1.0, 1.0 - float(distance_value)))
            if similarity >= min_similarity:
                results.append({
                    "entity_type": document.doc_type,
                    "entity_id": document.id,
                    "version": document.version_tag or "current",
                    "content": f"{document.title}\n{chunk.heading or ''}\n{chunk.content}".strip(),
                    "score": similarity,
                    "citation": {
                        "regulation": document.title,
                        "clause": chunk.section_ref or "Not specified",
                        "policy": document.title,
                        "document_code": document.doc_code,
                        "filename": document.filename,
                    },
                })
        return results

    async def search_regulatory(self, vector: list[float], limit: int, min_similarity: float,
                                entity_type: str | None = None):
        distance = ComplianceObligation.embedding.cosine_distance(vector)
        stmt = (
            select(RegulatoryDocument, ComplianceObligation, distance.label("distance"))
            .join(ComplianceObligation, ComplianceObligation.document_id == RegulatoryDocument.id)
            .where(
                RegulatoryDocument.status == "ACTIVE",
                ComplianceObligation.embedding.is_not(None),
            )
            .order_by(distance)
            .limit(limit)
        )
        if entity_type:
            requested_type = entity_type.upper()
            if requested_type not in {"REGULATION", "REGULATORY", "REGULATORY_DOCUMENT"}:
                stmt = stmt.where(RegulatoryDocument.regulator == requested_type)
        rows = (await self.session.execute(stmt)).all()
        results = []
        for document, obligation, distance_value in rows:
            similarity = max(0.0, min(1.0, 1.0 - float(distance_value)))
            if similarity >= min_similarity:
                results.append({
                    "entity_type": "REGULATORY_DOCUMENT",
                    "entity_id": document.id,
                    "version": document.version_tag or "current",
                    "content": obligation.obligation_text,
                    "score": similarity,
                    "citation": {
                        "regulation": f"{document.regulator}: {document.title}",
                        "clause": obligation.clause_ref or "Not specified",
                    },
                })
        return results

    async def list_active_regulatory_documents(self, entity_type: str | None = None):
        stmt = select(RegulatoryDocument).where(RegulatoryDocument.status == "ACTIVE")
        if entity_type:
            requested_type = entity_type.upper()
            if requested_type not in {"REGULATION", "REGULATORY", "REGULATORY_DOCUMENT"}:
                stmt = stmt.where(RegulatoryDocument.regulator == requested_type)
        rows = (await self.session.execute(stmt.order_by(RegulatoryDocument.id))).scalars().all()
        return list(rows)

    async def lexical_search(self, query: str, limit: int, entity_type: str | None = None):
        stmt = (
            select(KnowledgeVersion, KnowledgeEmbedding)
            .join(KnowledgeEmbedding, KnowledgeEmbedding.version_id == KnowledgeVersion.id)
            .join(ReviewRequest, ReviewRequest.id == KnowledgeVersion.approved_review_id)
            .where(
                KnowledgeVersion.version_status == "PUBLISHED",
                ReviewRequest.review_status.in_(("APPROVED", "PUBLISHED")),
                KnowledgeEmbedding.published.is_(True),
                KnowledgeVersion.effective_date.is_not(None),
                KnowledgeVersion.effective_date <= date.today(),
                (KnowledgeVersion.expiry_date.is_(None) | (KnowledgeVersion.expiry_date >= date.today())),
                KnowledgeEmbedding.content.ilike(f"%{query}%"),
            )
            .order_by(KnowledgeVersion.published_at.desc(), KnowledgeVersion.id.desc())
            .limit(limit)
        )
        if entity_type:
            stmt = stmt.where(KnowledgeVersion.entity_type == entity_type.upper())
        rows = (await self.session.execute(stmt)).all()
        return [{"version": version, "content": embedding.content, "score": 0.6}
                for version, embedding in rows]
