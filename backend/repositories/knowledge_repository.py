from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_embedding import KnowledgeEmbedding
from models.knowledge_version import KnowledgeVersion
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
