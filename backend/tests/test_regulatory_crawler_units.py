import asyncio
from contextlib import asynccontextmanager

import agents.regulatory_crawler as regulatory_crawler
from schemas.monitoring_schemas import IngestResult
from services.scrapers import crawl_cert_in


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None


class _SessionFactory:
    def __call__(self):
        return _Session()


class _Pipeline:
    def schedule(self, *_args, **_kwargs):
        del _args, _kwargs
        return None


class _Fetcher:
    def __init__(self, *, error=None, html="<html></html>"):
        self.error = error
        self.html = html

    @asynccontextmanager
    async def client(self):
        yield object()

    async def get_text(self, _client, _url):
        del _client, _url
        if self.error:
            raise self.error
        return self.html


async def _unused_ingest(request):
    return IngestResult(
        document_id=1,
        doc_code=request.doc_code,
        event="NEW_DOC",
        changed=True,
        sha256_hash="hash",
        version_tag="v1.0",
        blob_path=request.filename,
        format="pdf",
    )


def test_cert_in_empty_public_list_is_reported_as_empty():
    result = asyncio.run(crawl_cert_in(_Fetcher(), _unused_ingest))

    assert result == [{"event": "NO_PUBLIC_DOCUMENTS", "error": "No public advisory documents were found"}]


def test_cert_in_fetch_failure_is_reported_as_failed():
    result = asyncio.run(crawl_cert_in(_Fetcher(error=RuntimeError("source offline")), _unused_ingest))

    assert result[0]["event"] == "FAILED"
    assert "Public CERT-In source unavailable" in result[0]["error"]


def test_unsupported_regulators_are_reported_without_database(monkeypatch):
    def unexpected_database_access():
        raise AssertionError("Unsupported sources should not require database access")

    monkeypatch.setattr(regulatory_crawler, "get_sessionmaker", unexpected_database_access)

    result = asyncio.run(regulatory_crawler.run_regulatory_crawl(["BCAS"], 2))

    assert result["targets"] == ["BCAS"]
    assert result["not_supported"] == ["BCAS"]
    assert result["total_processed"] == 0
    assert result["ingested_documents"] == {}


def test_failed_and_empty_crawls_are_not_counted_as_processed(monkeypatch):
    async def fake_crawler(_fetcher, _ingest, _max_items):
        del _fetcher, _ingest, _max_items
        return [
            {"event": "NEW_DOC"},
            {"event": "FAILED"},
            {"event": "NO_PUBLIC_DOCUMENTS"},
        ]

    monkeypatch.setattr(regulatory_crawler, "get_sessionmaker", lambda: _SessionFactory())
    monkeypatch.setattr(regulatory_crawler, "get_settings", lambda: object())
    monkeypatch.setattr(regulatory_crawler, "build_monitoring_agent", lambda *_: object())
    monkeypatch.setattr(regulatory_crawler, "get_pipeline", lambda: _Pipeline())
    monkeypatch.setattr(regulatory_crawler.providers, "source_fetcher", lambda: object())
    monkeypatch.setitem(regulatory_crawler.CRAWLERS, "DGCA", fake_crawler)

    result = asyncio.run(regulatory_crawler.run_regulatory_crawl(["DGCA"], 3))

    assert result["total_processed"] == 1
    assert [item["event"] for item in result["ingested_documents"]["DGCA"]] == [
        "NEW_DOC", "FAILED", "NO_PUBLIC_DOCUMENTS",
    ]
