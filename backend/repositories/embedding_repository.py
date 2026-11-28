from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.knowledge_embedding import KnowledgeEmbedding
from models.knowledge_version import KnowledgeVersion
from services.governance_exceptions import GovernanceConflictError


class EmbeddingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def publish_version(self, version: KnowledgeVersion) -> KnowledgeEmbedding:
        if not version.embedding:
            raise GovernanceConflictError(
                "This approved version has no embedding. Recreate it after configuring Azure OpenAI embeddings."
            )
        await self.session.execute(
            update(KnowledgeEmbedding)
            .where(KnowledgeEmbedding.entity_type == version.entity_type,
                   KnowledgeEmbedding.entity_id == version.entity_id)
            .values(published=False)
        )
        existing = (await self.session.execute(
            select(KnowledgeEmbedding).where(KnowledgeEmbedding.version_id == version.id)
        )).scalar_one_or_none()
        if existing is None:
            existing = KnowledgeEmbedding(
                version_id=version.id,
                entity_type=version.entity_type,
                entity_id=version.entity_id,
                source_table="knowledge_versions",
                content=version.search_text or "",
                embedding=version.embedding,
                published=True,
            )
            self.session.add(existing)
        else:
            existing.content = version.search_text or ""
            existing.embedding = version.embedding
            existing.published = True
        await self.session.flush()
        return existing

    async def unpublish_entity_except(self, entity_type: str, entity_id: int, version_id: int) -> None:
        await self.session.execute(
            update(KnowledgeEmbedding)
            .where(KnowledgeEmbedding.entity_type == entity_type,
                   KnowledgeEmbedding.entity_id == entity_id,
                   KnowledgeEmbedding.version_id != version_id)
            .values(published=False)
        )
