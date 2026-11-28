from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from services.citation_service import CitationService
from services.rag_service import RagService
from settings import Settings

log = logging.getLogger("aerocomply.copilot")


class ComplianceCopilotAgent:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.settings = settings
        self.rag = RagService(session, settings)

    async def chat(self, question: str) -> dict:
        question = question.strip()
        if not question or len(question) > self.settings.copilot_max_question_chars:
            from services.copilot_exceptions import CopilotValidationError
            raise CopilotValidationError(
                f"Question must contain 1 to {self.settings.copilot_max_question_chars} characters"
            )
        response = await self.rag.chat(question)
        log.info("copilot chat completed", extra={
            "source_count": len(response["sources"]),
            "confidence_score": response["confidence_score"],
        })
        return response

    async def search(self, query: str, entity_type: str | None, limit: int) -> list[dict]:
        query = query.strip()
        if not query or len(query) > self.settings.copilot_max_question_chars:
            from services.copilot_exceptions import CopilotValidationError
            raise CopilotValidationError(
                f"Query must contain 1 to {self.settings.copilot_max_question_chars} characters"
            )
        hits = await self.rag.search(query, entity_type, limit)
        results = [CitationService.format(hit) for hit in hits]
        log.info("copilot search completed", extra={"result_count": len(results)})
        return results
