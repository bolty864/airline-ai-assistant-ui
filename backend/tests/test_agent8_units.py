from __future__ import annotations

import asyncio
import hashlib
from types import SimpleNamespace

from services import vector_search_service
from services.rag_service import RagService, NO_EVIDENCE
from services import response_generator
from services.response_generator import ResponseGenerator
from services.vector_search_service import VectorSearchService


class _FakeKnowledge:
    def __init__(self, enterprise=None, published=None, regulatory=None, regulatory_documents=None):
        self.enterprise = enterprise or []
        self.published = published or []
        self.regulatory = regulatory or []
        self.regulatory_documents = regulatory_documents or []
        self.calls = []

    async def search_published(self, *args, **kwargs):
        self.calls.append(("published", args, kwargs))
        return self.published

    async def search_enterprise(self, *args, **kwargs):
        self.calls.append(("enterprise", args, kwargs))
        return self.enterprise

    async def search_regulatory(self, *args, **kwargs):
        self.calls.append(("regulatory", args, kwargs))
        return self.regulatory

    async def list_active_regulatory_documents(self, entity_type=None):
        self.calls.append(("regulatory_documents", entity_type))
        return self.regulatory_documents


class _FakeEmbeddings:
    def __init__(self, vectors):
        self.vectors = vectors

    async def create(self, **kwargs):
        vectors = self.vectors[:len(kwargs["input"]) if isinstance(kwargs["input"], list) else 1]
        return SimpleNamespace(data=[
            SimpleNamespace(index=index, embedding=vector) for index, vector in enumerate(vectors)
        ])


def _settings(**overrides):
    values = {
        "azure_openai_embedding_deployment": "fake-embedding",
        "copilot_top_k": 6,
        "copilot_min_similarity": 0.5,
        "local_storage_root": None,
        "azure_storage_connection_string": None,
        "knowledge_base_document_name": "CARE Airlines Enterprise Policy Knowledge Base.docx",
        "knowledge_base_blob_container": "knowledge-base",
        "regulatory_blob_container": "regulatory-docs",
        "source_max_bytes": 50 * 1024 * 1024,
        "max_clause_chars": 6000,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_agent8_searches_enterprise_and_regulatory_evidence(monkeypatch):
    client = SimpleNamespace(embeddings=_FakeEmbeddings([[1.0, 0.0]]))
    monkeypatch.setattr(vector_search_service, "get_openai_client", lambda: client)
    service = VectorSearchService.__new__(VectorSearchService)
    service.settings = _settings()
    service.knowledge = _FakeKnowledge(
        enterprise=[{
            "entity_type": "POLICY", "entity_id": 4, "version": "v1.0",
            "content": "Policy evidence", "score": 0.8,
            "citation": {
                "policy": "CARE policy",
                "filename": "CARE Airlines Enterprise Policy Knowledge Base.docx",
            },
        }],
        regulatory=[{
            "entity_type": "REGULATORY_DOCUMENT", "entity_id": 9, "version": "v2.0",
            "content": "DGCA evidence", "score": 0.9, "citation": {"regulation": "DGCA CAR"},
        }],
    )

    results = asyncio.run(service.search("How long are passenger records retained?"))

    assert [call[0] for call in service.knowledge.calls] == ["published", "enterprise", "regulatory"]
    assert [item["source_id"] for item in results] == [1, 2]
    assert [item["entity_type"] for item in results] == ["REGULATORY_DOCUMENT", "POLICY"]


def test_agent8_searches_active_regulatory_blobs_when_no_obligations_match(monkeypatch):
    blob_bytes = b"active regulatory source"
    document = SimpleNamespace(
        id=11,
        regulator="DGCA",
        title="The Aircraft Rules",
        filename="aircraft-rules.pdf",
        blob_path="aircraft-rules.pdf",
        version_tag="v1.0",
        sha256_hash=hashlib.sha256(blob_bytes).hexdigest(),
    )
    client = SimpleNamespace(embeddings=_FakeEmbeddings([[1.0, 0.0]]))
    monkeypatch.setattr(vector_search_service, "get_openai_client", lambda: client)

    class _BlobStorage:
        def __init__(self, settings):
            assert settings.local_storage_root == "test-blobs"

        async def download(self, path, max_bytes=None):
            assert path == document.blob_path
            assert max_bytes == 50 * 1024 * 1024
            return blob_bytes

    class _Parser:
        def parse(self, filename, data):
            assert filename == document.filename
            assert data == blob_bytes
            return SimpleNamespace(text="\u20187B. An incident shall be reported promptly.")

    monkeypatch.setattr(vector_search_service, "BlobStorageService", _BlobStorage)
    monkeypatch.setattr(vector_search_service, "ParserFactory", _Parser)
    service = VectorSearchService.__new__(VectorSearchService)
    service.settings = _settings(local_storage_root="test-blobs")
    service.knowledge = _FakeKnowledge(regulatory_documents=[document])

    async def _no_knowledge_base_fallback(query_vector, limit, client):
        assert query_vector == [1.0, 0.0] and limit == 6 and client is not None
        return []

    service._search_blob_knowledge_base = _no_knowledge_base_fallback
    results = asyncio.run(service.search("How must an accident be reported?"))

    assert len(results) == 1
    assert results[0]["entity_type"] == "REGULATORY_DOCUMENT"
    assert results[0]["entity_id"] == 11
    assert results[0]["citation"] == {"regulation": "DGCA: The Aircraft Rules", "clause": "7B"}
    assert "reported promptly" in results[0]["content"]


def test_agent8_reads_blob_knowledge_base_when_policy_index_is_empty(monkeypatch):
    vector_search_service._KNOWLEDGE_BASE_EMBEDDINGS.clear()
    client = SimpleNamespace(embeddings=_FakeEmbeddings([[1.0, 0.0], [1.0, 0.0]]))
    monkeypatch.setattr(vector_search_service, "get_openai_client", lambda: client)

    class _DocumentService:
        filename = "CARE Airlines Enterprise Policy Knowledge Base.docx"
        canonical_blob_path = "knowledge-base/policies/CARE Airlines Enterprise Policy Knowledge Base.docx"

        def __init__(self, blob, settings):
            self.blob = blob
            self.settings = settings

        async def get_document(self):
            assert self.blob is not None and self.settings is not None
            return {
                "content": "# CARE Airlines Policy\n## Record retention\nPassenger records are retained for seven years.",
                "sha256": "a" * 64,
            }

    monkeypatch.setattr(vector_search_service, "KnowledgeBaseDocumentService", _DocumentService)
    service = VectorSearchService.__new__(VectorSearchService)
    service.settings = _settings(local_storage_root="test-blobs")

    results = asyncio.run(service._search_blob_knowledge_base([1.0, 0.0], 3, client))

    assert results
    assert "seven years" in results[0]["content"]
    assert results[0]["citation"]["policy"] == "CARE Airlines Policy"


def test_agent8_checks_blob_knowledge_base_when_other_policies_are_indexed(monkeypatch):
    client = SimpleNamespace(embeddings=_FakeEmbeddings([[1.0, 0.0]]))
    monkeypatch.setattr(vector_search_service, "get_openai_client", lambda: client)
    service = VectorSearchService.__new__(VectorSearchService)
    service.settings = _settings()
    service.knowledge = _FakeKnowledge(enterprise=[{
        "entity_type": "POLICY",
        "entity_id": 3,
        "version": "v1.0",
        "content": "An unrelated policy.",
        "score": 0.7,
        "citation": {"policy": "Other policy", "filename": "other_policy.docx"},
    }])
    fallback_called = False

    async def _fallback(query_vector, limit, client):
        nonlocal fallback_called
        assert query_vector == [1.0, 0.0] and limit == 6 and client is not None
        fallback_called = True
        return [{
            "entity_type": "POLICY",
            "entity_id": 0,
            "version": "current",
            "content": "CARE policy content",
            "score": 0.9,
            "citation": {"policy": "CARE policy"},
        }]

    service._search_blob_knowledge_base = _fallback

    results = asyncio.run(service.search("What does the CARE policy say?"))

    assert fallback_called
    assert any(item["content"] == "CARE policy content" for item in results)


def test_agent8_answers_natural_question_using_retrieved_sources():
    source = {
        "source_id": 1,
        "entity_type": "POLICY",
        "entity_id": 7,
        "version": "v1.0",
        "content": "Passenger records are retained for seven years.",
        "score": 0.82,
        "citation": {"policy": "CARE Airlines policy", "clause": "4.2"},
    }

    class _Search:
        async def search(self, question):
            assert question == "How long are passenger records kept?"
            return [source]

    class _Generator:
        async def generate(self, question, evidence):
            assert question == "How long are passenger records kept?"
            assert evidence == [source]
            return {"answer": "Passenger records are retained for seven years.", "source_ids": [1]}

    agent = RagService.__new__(RagService)
    agent.vector_search = _Search()
    agent.generator = _Generator()

    response = asyncio.run(agent.chat("How long are passenger records kept?"))

    assert response["answer"] == "Passenger records are retained for seven years."
    assert response["sources"][0]["clause"] == "4.2"
    assert response["confidence_score"] == 0.82


def test_agent8_returns_no_evidence_when_no_document_matches():
    class _Search:
        async def search(self, question):
            assert question == "What is the best holiday destination?"
            return []

    agent = RagService.__new__(RagService)
    agent.vector_search = _Search()

    response = asyncio.run(agent.chat("What is the best holiday destination?"))

    assert response == {"answer": NO_EVIDENCE, "sources": [], "confidence_score": 0.0}


def test_response_generator_accepts_unified_source_records(monkeypatch):
    observed = {}

    class _Chat:
        async def create(self, **kwargs):
            observed["payload"] = kwargs["messages"][-1]["content"]
            observed["max_completion_tokens"] = kwargs["max_completion_tokens"]
            observed["reasoning_effort"] = kwargs["reasoning_effort"]
            observed["temperature"] = kwargs.get("temperature")
            observed["response_format"] = kwargs["response_format"]
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(content='{"answer":"Keep records for seven years.","source_ids":[1,99]}')
            )])

    monkeypatch.setattr(
        response_generator,
        "get_openai_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=_Chat())),
    )
    settings = SimpleNamespace(
        copilot_max_context_chars=1000,
        copilot_max_completion_tokens=900,
        azure_openai_deployment="fake-chat",
    )
    evidence = [{
        "source_id": 1,
        "entity_type": "POLICY",
        "entity_id": 7,
        "version": "v1.0",
        "content": "Passenger records are retained for seven years.",
        "score": 0.82,
        "citation": {"policy": "CARE Airlines policy"},
    }]

    result = asyncio.run(ResponseGenerator(settings).generate("How long are records kept?", evidence))

    assert result == {"answer": "Keep records for seven years.", "source_ids": [1]}
    assert '"source_id": 1' in observed["payload"]
    assert "Passenger records are retained for seven years." in observed["payload"]
    assert observed["max_completion_tokens"] == 900
    assert observed["reasoning_effort"] == "low"
    assert observed["temperature"] is None
    assert observed["response_format"]["type"] == "json_schema"
