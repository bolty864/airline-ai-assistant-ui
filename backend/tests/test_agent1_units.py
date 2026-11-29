from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from agents.regulatory_monitoring_agent import (
    DocumentNotRegisteredError,
    RegulatoryMonitoringAgent,
    bump_version,
)
from api.monitoring_routes import health_check
from services.parser_factory import ParserFactory
from services.scrapers import sanitize_doc_code
from settings import Settings


def test_doc_code_is_unique_per_url():
    a = sanitize_doc_code("DGCA", "View", "https://dgca.gov.in/a.pdf")
    b = sanitize_doc_code("DGCA", "View", "https://dgca.gov.in/b.pdf")
    assert a != b and a.startswith("DGCA_View_") and a == sanitize_doc_code("DGCA", "View", "https://dgca.gov.in/a.pdf")


def test_bump_version():
    assert bump_version("v1.0") == "v1.1" and bump_version("v2.9") == "v2.10" and bump_version(None) == "v1.1"


def test_format_from_content_not_extension():
    assert ParserFactory.detect_format("car.pdf", b"<!DOCTYPE html><html>error</html>") == "html"
    assert RegulatoryMonitoringAgent._filename("CAR 3/IV.pdf", "html") == "IV.html"
    assert RegulatoryMonitoringAgent._filename("DGCA CAR v2.pdf", "pdf") == "DGCA_CAR_v2.pdf"


def test_health_reports_configured_deployment_names(monkeypatch):
    class Session:
        async def execute(self, _query):
            return None

    class BlobService:
        async def healthy(self):
            return True

    monkeypatch.setattr("api.monitoring_routes.providers.blob_service", lambda: BlobService())
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    settings = Settings(
        azure_openai_endpoint="https://example.openai.azure.com/",
        azure_openai_key="test-key",
        azure_openai_deployment="airline-gpt-deployment",
        azure_openai_embedding_deployment="airline-embedding-deployment",
        local_storage_root="test-blobs",
    )

    result = asyncio.run(health_check(request, Session(), settings))

    assert result.llm_configured
    assert result.embedding_configured
    assert result.llm_deployment == "airline-gpt-deployment"
    assert result.embedding_deployment == "airline-embedding-deployment"


def test_delete_document_removes_blob_and_database_record_and_logs_audit():
    events = []
    document = SimpleNamespace(id=12, doc_code="DGCA_TEST", blob_path="DGCA_TEST.pdf")

    class Documents:
        async def get_by_doc_code(self, _doc_code):
            return document

        async def delete(self, value):
            assert value is document
            events.append("database_delete")

    class Audit:
        async def log(self, event_type, _doc_code, details):
            events.append((event_type, details["blob_deleted"]))

    class Blob:
        async def delete(self, blob_path):
            assert blob_path == document.blob_path
            events.append("blob_delete")
            return True

    class Session:
        async def commit(self):
            events.append("commit")

    agent = RegulatoryMonitoringAgent(
        session=Session(),
        documents=Documents(),
        audit=Audit(),
        blob=Blob(),
        fetcher=None,
        parsers=None,
        settings=Settings(),
    )

    result = asyncio.run(agent.delete_document("DGCA_TEST"))

    assert result["document_id"] == 12
    assert result["deleted_blob"] is True
    assert events == ["blob_delete", ("DOC_DELETED", True), "database_delete", "commit"]


def test_delete_document_unknown_code_returns_not_registered():
    class Documents:
        async def get_by_doc_code(self, _doc_code):
            return None

    agent = RegulatoryMonitoringAgent(
        session=None,
        documents=Documents(),
        audit=None,
        blob=None,
        fetcher=None,
        parsers=None,
        settings=Settings(),
    )

    with pytest.raises(DocumentNotRegisteredError):
        asyncio.run(agent.delete_document("MISSING"))


def test_permanent_document_delete_route_is_registered():
    from main import app

    operation = app.openapi()["paths"]["/api/documents/{doc_code}"]
    assert "delete" in operation
