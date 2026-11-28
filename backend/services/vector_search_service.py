from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from repositories.knowledge_repository import KnowledgeRepository
from services.copilot_exceptions import CopilotServiceError
from services.openai_client import get_openai_client
from settings import Settings


class VectorSearchService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings
        self.knowledge = KnowledgeRepository(session)

    async def search(self, query: str, entity_type: str | None = None, limit: int | None = None):
        try:
            response = await get_openai_client().embeddings.create(
                model=self.settings.azure_openai_embedding_deployment,
                input=query,
            )
        except Exception as exc:
            raise CopilotServiceError("Could not generate the search embedding") from exc
        if not response.data:
            raise CopilotServiceError("Azure OpenAI returned no search embedding")
        return await self.knowledge.search_published(
            response.data[0].embedding,
            limit=limit or self.settings.copilot_top_k,
            min_similarity=self.settings.copilot_min_similarity,
            entity_type=entity_type,
        )
