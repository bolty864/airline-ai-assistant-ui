from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from services.citation_service import CitationService
from services.response_generator import ResponseGenerator
from services.vector_search_service import VectorSearchService
from settings import Settings

log = logging.getLogger("aerocomply.copilot.rag")

NO_EVIDENCE = "No approved compliance evidence found."


class RagService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.settings = settings
        self.vector_search = VectorSearchService(session, settings)
        self.generator = ResponseGenerator(settings)

    async def search(self, query: str, entity_type: str | None = None, limit: int | None = None):
        return await self.vector_search.search(query, entity_type, limit)

    async def chat(self, question: str):
        evidence = await self.vector_search.search(question)
        if not evidence:
            log.info("copilot found no approved evidence")
            return {"answer": NO_EVIDENCE, "sources": [], "confidence_score": 0.0}

        generated = await self.generator.generate(question, evidence)
        selected = [item for item in evidence if item["source_id"] in generated["source_ids"]]
        if not selected:
            return {"answer": NO_EVIDENCE, "sources": [], "confidence_score": 0.0}
        sources = [CitationService.format(item) for item in selected]
        confidence = min(item["score"] for item in selected)
        return {
            "answer": generated["answer"],
            "sources": sources,
            "confidence_score": round(confidence, 4),
        }
