from __future__ import annotations

import asyncio
import hashlib
import logging

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from agents.policy_mapping.documents import Chunk, chunk_document, embedding_text
from repositories.knowledge_repository import KnowledgeRepository
from services.copilot_exceptions import CopilotServiceError
from services.blob_storage import BlobNotFoundError, BlobStorageService
from services.clause_splitter import Clause, ClauseSplitter
from services.document_types import DocumentParseError
from services.knowledge_base_document_service import KnowledgeBaseDocumentService
from services.openai_client import get_openai_client
from services.parser_factory import ParserFactory
from settings import Settings

log = logging.getLogger("aerocomply.copilot.search")
_KNOWLEDGE_BASE_EMBEDDINGS: dict[str, tuple[str, list[Chunk], list[list[float]]]] = {}
_REGULATORY_DOCUMENT_EMBEDDINGS: dict[
    str, tuple[dict, list[Clause], np.ndarray]
] = {}


class VectorSearchService:
    def __init__(self, session: AsyncSession, settings: Settings):
        self.session = session
        self.settings = settings
        self.knowledge = KnowledgeRepository(session)

    async def search(self, query: str, entity_type: str | None = None, limit: int | None = None):
        try:
            client = get_openai_client()
            response = await client.embeddings.create(
                model=self.settings.azure_openai_embedding_deployment,
                input=query,
            )
        except Exception as exc:
            raise CopilotServiceError("Could not generate the search embedding") from exc
        if not response.data:
            raise CopilotServiceError("Azure OpenAI returned no search embedding")
        query_vector = response.data[0].embedding
        top_k = limit or self.settings.copilot_top_k
        min_similarity = self.settings.copilot_min_similarity
        try:
            published = await self.knowledge.search_published(
                query_vector, limit=top_k, min_similarity=min_similarity, entity_type=entity_type,
            )
            enterprise = await self.knowledge.search_enterprise(
                query_vector, limit=top_k, min_similarity=min_similarity, entity_type=entity_type,
            )
            regulatory = await self.knowledge.search_regulatory(
                query_vector, limit=top_k, min_similarity=min_similarity, entity_type=entity_type,
            )
            if not regulatory:
                regulatory = await self._search_regulatory_documents(
                    query_vector, entity_type, top_k, min_similarity, client,
                )
        except CopilotServiceError:
            raise
        except Exception as exc:
            raise CopilotServiceError("Could not search approved compliance evidence") from exc

        if entity_type is None and not any(
            item["citation"].get("filename", "").casefold() == self.settings.knowledge_base_document_name.casefold()
            for item in enterprise
        ):
            enterprise.extend(await self._search_blob_knowledge_base(query_vector, top_k, client))

        results = []
        for item in published:
            version = item["version"]
            results.append({
                "entity_type": version.entity_type,
                "entity_id": version.entity_id,
                "version": version.version_number,
                "content": item["content"],
                "score": item["score"],
                "citation": version.content or {},
            })
        results.extend(enterprise)
        results.extend(regulatory)
        results.sort(key=lambda item: item["score"], reverse=True)
        for source_id, item in enumerate(results[:top_k], 1):
            item["source_id"] = source_id
        return results[:top_k]

    async def _search_blob_knowledge_base(self, query_vector: list[float], limit: int, client) -> list[dict]:
        if not (self.settings.local_storage_root or self.settings.azure_storage_connection_string):
            log.warning("Knowledge-base blob fallback skipped because blob storage is not configured")
            return []
        document_service = KnowledgeBaseDocumentService(BlobStorageService(self.settings), self.settings)
        try:
            document = await document_service.get_document()
        except BlobNotFoundError:
            log.warning("Configured copilot knowledge-base blob was not found",
                        extra={"blob_path": document_service.canonical_blob_path})
            return []
        except Exception as exc:
            raise CopilotServiceError("Could not read the configured copilot knowledge-base document") from exc

        title, chunks = chunk_document(document["content"].splitlines())
        if not chunks:
            log.warning("Configured copilot knowledge-base document contains no searchable sections",
                        extra={"blob_path": document_service.canonical_blob_path})
            return []
        title = title or document_service.filename
        cached = _KNOWLEDGE_BASE_EMBEDDINGS.get(document["sha256"])
        if cached is None:
            try:
                response = await client.embeddings.create(
                    model=self.settings.azure_openai_embedding_deployment,
                    input=[embedding_text(title, chunk) for chunk in chunks],
                )
            except Exception as exc:
                raise CopilotServiceError("Could not generate knowledge-base search embeddings") from exc
            if not response.data:
                raise CopilotServiceError("Azure OpenAI returned no knowledge-base embeddings")
            ordered_vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
            if len(ordered_vectors) != len(chunks):
                raise CopilotServiceError("Azure OpenAI returned an incomplete set of knowledge-base embeddings")
            cached = (title, chunks, ordered_vectors)
            _KNOWLEDGE_BASE_EMBEDDINGS.clear()
            _KNOWLEDGE_BASE_EMBEDDINGS[document["sha256"]] = cached
        title, chunks, chunk_vectors = cached

        scored = []
        for chunk, chunk_vector in zip(chunks, chunk_vectors):
            score = _cosine_similarity(query_vector, chunk_vector)
            if score >= self.settings.copilot_min_similarity:
                scored.append({
                    "entity_type": "POLICY",
                    "entity_id": 0,
                    "version": "current",
                    "content": f"{title}\n{chunk.heading or ''}\n{chunk.content}".strip(),
                    "score": score,
                    "citation": {
                        "regulation": title,
                        "clause": chunk.section_ref or "Not specified",
                        "policy": title,
                    },
                })
        return sorted(scored, key=lambda item: item["score"], reverse=True)[:limit]

    async def _search_regulatory_documents(
        self, query_vector: list[float], entity_type: str | None, limit: int,
        min_similarity: float, client,
    ) -> list[dict]:
        if not (self.settings.local_storage_root or self.settings.azure_storage_connection_string):
            log.warning("Regulatory-document fallback skipped because blob storage is not configured")
            return []

        documents = await self.knowledge.list_active_regulatory_documents(entity_type)
        blob = BlobStorageService(self.settings)
        parser = ParserFactory()
        splitter = ClauseSplitter(self.settings.max_clause_chars)
        scored = []
        seen_hashes = set()

        for document in documents:
            if document.sha256_hash in seen_hashes:
                continue
            seen_hashes.add(document.sha256_hash)
            cache_key = f"{self.settings.azure_openai_embedding_deployment}:{document.sha256_hash}"
            cached = _REGULATORY_DOCUMENT_EMBEDDINGS.get(cache_key)
            if cached is None:
                try:
                    data = await blob.download(document.blob_path, max_bytes=self.settings.source_max_bytes)
                except BlobNotFoundError:
                    log.warning("Active regulatory document blob was not found",
                                extra={"document_id": document.id})
                    continue
                if hashlib.sha256(data).hexdigest() != document.sha256_hash:
                    log.warning("Active regulatory document blob hash does not match its registry",
                                extra={"document_id": document.id})
                    continue
                try:
                    parsed = await asyncio.to_thread(parser.parse, document.filename or document.blob_path, data)
                except DocumentParseError as exc:
                    log.warning("Active regulatory document could not be parsed",
                                extra={"document_id": document.id, "error": str(exc)})
                    continue

                clauses = await asyncio.to_thread(splitter.split, parsed.text)
                if not clauses:
                    log.warning("Active regulatory document contains no searchable text",
                                extra={"document_id": document.id})
                    continue
                title = f"{document.regulator}: {document.title}"
                texts = [
                    f"{title} > Clause {clause.clause_number} {clause.heading}\n{clause.text}".strip()
                    for clause in clauses
                ]
                vectors = []
                try:
                    for start in range(0, len(texts), 96):
                        response = await client.embeddings.create(
                            model=self.settings.azure_openai_embedding_deployment,
                            input=texts[start:start + 96],
                        )
                        if len(response.data) != len(texts[start:start + 96]):
                            raise CopilotServiceError(
                                "Azure OpenAI returned an incomplete set of regulatory-document embeddings"
                            )
                        vectors.extend(item.embedding for item in sorted(response.data, key=lambda item: item.index))
                except CopilotServiceError:
                    raise
                except Exception as exc:
                    raise CopilotServiceError(
                        "Could not generate regulatory-document search embeddings"
                    ) from exc

                metadata = {
                    "id": document.id,
                    "regulator": document.regulator,
                    "title": document.title,
                    "version": document.version_tag or "current",
                }
                cached = (metadata, clauses, np.asarray(vectors, dtype=np.float32))
                _REGULATORY_DOCUMENT_EMBEDDINGS[cache_key] = cached

            metadata, clauses, vectors = cached
            query = np.asarray(query_vector, dtype=np.float32)
            query_norm = np.linalg.norm(query)
            vector_norms = np.linalg.norm(vectors, axis=1)
            if not query_norm:
                continue
            similarities = np.divide(
                vectors @ query,
                vector_norms * query_norm,
                out=np.zeros(len(vectors), dtype=np.float32),
                where=vector_norms != 0,
            )
            for index in np.flatnonzero(similarities >= min_similarity):
                clause = clauses[int(index)]
                score = float(similarities[index])
                clause_ref = clause.clause_number.split("#", 1)[0]
                scored.append({
                    "entity_type": "REGULATORY_DOCUMENT",
                    "entity_id": metadata["id"],
                    "version": metadata["version"],
                    "content": clause.text,
                    "score": score,
                    "citation": {
                        "regulation": f"{metadata['regulator']}: {metadata['title']}",
                        "clause": clause_ref or "Not specified",
                    },
                })

        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:limit]


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    if not left_norm or not right_norm:
        return 0.0
    return max(0.0, min(1.0, dot / (left_norm * right_norm)))
