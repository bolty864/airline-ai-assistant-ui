from __future__ import annotations

import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession

from services.citation_service import CitationService
from services.response_generator import ResponseGenerator
from services.vector_search_service import VectorSearchService
from settings import Settings

log = logging.getLogger("aerocomply.copilot.rag")

_COMPLIANCE_CONTEXT = re.compile(
    r"\b(compliance|regulat(?:ion|ory)|dgca|cert[\s-]?in|dpdp|gdpr|rbi|sebi|icao|aviation|"
    r"obligation|clause|policy|policies|control|controls|audit|gap|gaps|remediat(?:ion|e)|"
    r"impact|security|incident|retention|reporting|requirement|requirements|standard|"
    r"overdue|approved|published)\b",
    re.IGNORECASE,
)
_CLAUSE_QUESTION = re.compile(r"\b(?:clause|section|article|rule)\s+\d", re.IGNORECASE)
_SUPPORTED_INTENT = re.compile(
    r"\b(what|which|who|where|when|how|explain|show|find|list|compare|summari[sz]e|"
    r"describe|identify|tell me|does|do|is|are|can you|could you)\b",
    re.IGNORECASE,
)
NO_EVIDENCE = "No approved compliance evidence found."


class RagService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.settings = settings
        self.vector_search = VectorSearchService(session, settings)
        self.generator = ResponseGenerator(settings)

    @staticmethod
    def is_compliance_question(question: str) -> bool:
        return bool(_COMPLIANCE_CONTEXT.search(question) or _CLAUSE_QUESTION.search(question))

    @classmethod
    def is_supported_question(cls, question: str) -> bool:
        return cls.is_compliance_question(question) and bool(_SUPPORTED_INTENT.search(question))

    async def search(self, query: str, entity_type: str | None = None, limit: int | None = None):
        if not self.is_compliance_question(query):
            return []
        return await self.vector_search.search(query, entity_type, limit)

    async def chat(self, question: str):
        if not self.is_supported_question(question):
            log.info("copilot rejected out-of-domain question")
            return {"answer": NO_EVIDENCE, "sources": [], "confidence_score": 0.0}
        evidence = await self.vector_search.search(question)
        if not evidence:
            log.info("copilot found no approved evidence")
            return {"answer": NO_EVIDENCE, "sources": [], "confidence_score": 0.0}

        generated = await self.generator.generate(question, evidence)
        selected = [item for item in evidence if item["version"].id in generated["source_ids"]]
        if not selected:
            return {"answer": NO_EVIDENCE, "sources": [], "confidence_score": 0.0}
        sources = [CitationService.format(item) for item in selected]
        confidence = min(item["score"] for item in selected)
        return {
            "answer": generated["answer"],
            "sources": sources,
            "confidence_score": round(confidence, 4),
        }
