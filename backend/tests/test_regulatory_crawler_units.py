import asyncio
from contextlib import asynccontextmanager

import agents.regulatory_crawler as regulatory_crawler
from schemas.monitoring_schemas import IngestResult
from services.scrapers import (
    CERT_IN_BASE,
    CERT_IN_LIST,
    _dgca_circular_candidates,
    crawl_cert_in,
    crawl_iata,
)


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


class _RoutingFetcher:
    def __init__(self, pages):
        self.pages = pages

    @asynccontextmanager
    async def client(self):
        yield object()

    async def get_text(self, _client, url):
        return self.pages[url]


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


def test_cert_in_follows_latest_year_archive_and_ingests_advisory_html():
    archive_url = f"{CERT_IN_BASE}s2cMainServlet?pageid=PUBADVLIST02&year=2026"
    advisory_url = f"{CERT_IN_BASE}s2cMainServlet?pageid=PUBVLNOTES02&VLCODE=CIAD-2026-0062"
    pages = {
        CERT_IN_LIST: '<a href="s2cMainServlet?pageid=PUBADVLIST02&year=2025">2025</a>'
                     '<a href="s2cMainServlet?pageid=PUBADVLIST02&year=2026">2026</a>',
        archive_url: '<a href="s2cMainServlet?pageid=PUBVLNOTES02&VLCODE=CIAD-2026-0062">'
                     'CERT-In Advisory CIAD-2026-0062</a>',
    }
    captured = []

    async def capture(request):
        captured.append(request)
        return await _unused_ingest(request)

    result = asyncio.run(crawl_cert_in(_RoutingFetcher(pages), capture, max_items=1))

    assert result[0]["event"] == "NEW_DOC"
    assert captured[0].source_url == advisory_url
    assert captured[0].filename.endswith(".html")
    assert captured[0].doc_code.startswith("CERTIN_")


def test_iata_does_not_ingest_non_binding_public_news_as_compliance_rules():
    async def unexpected_ingest(_request):
        raise AssertionError("Non-binding public news must not enter obligation extraction")

    result = asyncio.run(crawl_iata(None, unexpected_ingest, max_items=1))

    assert result[0]["event"] == "NO_PUBLIC_DOCUMENTS"
    assert "require member access" in result[0]["error"]
    assert "non-binding" in result[0]["error"]


def test_dgca_uses_circular_dynamic_pdf_links_not_unrelated_page_pdfs():
    result = _dgca_circular_candidates([
        {"text": "FTO Ranking April-2026", "href": "https://example.test/ranking.pdf", "dataUrl": None},
        {"text": "ATC 1 of 2026 - Passenger booking details", "href": "",
         "dataUrl": "dynamicPdf/encoded%2Fdocument"},
        {"text": "ATC 6 of 2026 - Latest circular", "href": "",
         "dataUrl": "dynamicPdf/latest%2Fdocument"},
        {"text": "ATC 2 of 2025 - Previous circular", "href": "",
         "dataUrl": "dynamicPdf/previous%2Fdocument"},
    ])

    assert result == [
        (
            "ATC 6 of 2026 - Latest circular",
            "https://www.dgca.gov.in/digigov-portal/Upload?flag=iframeAttachView&attachId=latest%2Fdocument",
        ),
        (
            "ATC 1 of 2026 - Passenger booking details",
            "https://www.dgca.gov.in/digigov-portal/Upload?flag=iframeAttachView&attachId=encoded%2Fdocument",
        ),
        (
            "ATC 2 of 2025 - Previous circular",
            "https://www.dgca.gov.in/digigov-portal/Upload?flag=iframeAttachView&attachId=previous%2Fdocument",
        ),
    ]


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
