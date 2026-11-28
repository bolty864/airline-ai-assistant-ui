from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_version import KnowledgeVersion
from repositories.embedding_cache_repository import EmbeddingCacheRepository
from services.embedding_service import EmbeddingService
from services.openai_client import get_openai_client
from settings import Settings

log = logging.getLogger("aerocomply.knowledge.search")


class SearchService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings

    async def search(self, query: str, entity_type: str | None = None, limit: int = 20):
        query = query.strip()
        if not query:
            return []
        if self.settings.azure_openai_endpoint and self.settings.azure_openai_key:
            try:
                embedder = EmbeddingService(
                    get_openai_client(),
                    self.settings.azure_openai_embedding_deployment,
                    EmbeddingCacheRepository(self.session),
                )
                vector = (await embedder.embed_many([query]))[0]
                distance = KnowledgeVersion.embedding.cosine_distance(vector)
                stmt = (select(KnowledgeVersion, distance.label("distance"))
                        .where(KnowledgeVersion.version_status == "PUBLISHED",
                               KnowledgeVersion.embedding.is_not(None))
                        .order_by(distance).limit(limit))
                if entity_type:
                    stmt = stmt.where(KnowledgeVersion.entity_type == entity_type.strip().upper())
                rows = await self.session.execute(stmt)
                return [{"version": row.KnowledgeVersion,
                         "score": max(0.0, min(1.0, 1.0 - float(row.distance)))} for row in rows.all()]
            except Exception:
                log.warning("Azure OpenAI KB search embedding failed; using text search", exc_info=True)

        stmt = (select(KnowledgeVersion).where(
            KnowledgeVersion.version_status == "PUBLISHED",
            KnowledgeVersion.search_text.ilike(f"%{query}%"),
        ).order_by(KnowledgeVersion.published_at.desc().nullslast(), KnowledgeVersion.id.desc()).limit(limit))
        if entity_type:
            stmt = stmt.where(KnowledgeVersion.entity_type == entity_type.strip().upper())
        rows = (await self.session.execute(stmt)).scalars().all()
        return [{"version": row, "score": 1.0 if query.lower() in (row.search_text or "").lower() else 0.5}
                for row in rows]
