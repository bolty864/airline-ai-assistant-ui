"""Public regulator crawlers: CERT-In (httpx + BeautifulSoup) and DGCA (Playwright, optional).

Each discovered document goes through the same ingest() as /api/ingest, so change detection,
storage, audit and the Agent 2/3 hand-off are identical.
"""
from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from schemas import IngestRequest, IngestResult
from services.source_fetcher import HEADERS, SourceFetcher

log = logging.getLogger(__name__)

IngestFn = Callable[[IngestRequest], Awaitable[IngestResult]]

CERT_IN_BASE = "https://www.cert-in.org.in/"
CERT_IN_LIST = "https://www.cert-in.org.in/s2cMainServlet?pageid=PUBADVLIST"
DGCA_CAR_PAGE = (
    "https://www.dgca.gov.in/digigov-portal/"
    "?dynamicPage=circularsRulesAirTran/7/3327/viewDynamicRuleContLvl2"
)


def sanitize_doc_code(prefix: str, raw_title: str, url: str) -> str:
    """Stable per URL. The URL hash stops different PDFs that share link text ("View", "Download")
    from overwriting each other as fake DOC_UPDATED events."""
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", raw_title.strip()).strip("_")[:50] or "Document"
    return f"{prefix}_{clean}_{hashlib.sha1(url.encode()).hexdigest()[:8]}"


def _dedupe(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen, out = set(), []
    for title, url in items:
        if url not in seen:
            seen.add(url)
            out.append((title, url))
    return out


async def _ingest_safely(ingest: IngestFn, req: IngestRequest, results: list[dict]) -> None:
    try:
        res = await ingest(req)
        results.append({"doc_code": res.doc_code, "title": req.title, "source_url": req.source_url,
                        "event": res.event})
    except Exception as exc:
        log.warning("Crawl item skipped", extra={"url": req.source_url, "error": str(exc)})
        results.append({"doc_code": req.doc_code, "title": req.title, "source_url": req.source_url,
                        "event": "FAILED", "error": str(exc)[:300]})


async def crawl_cert_in(fetcher: SourceFetcher, ingest: IngestFn, max_items: int = 2,
                        list_url: str = CERT_IN_LIST, base_url: str = CERT_IN_BASE) -> list[dict]:
    results: list[dict] = []
    try:
        async with fetcher.client() as client:
            soup = BeautifulSoup(await fetcher.get_text(client, list_url), "html.parser")
            archives = []
            for a in soup.find_all("a", href=True):
                match = re.search(r"PUBADVLIST02[^\"']*year=(\d{4})", a["href"], re.I)
                if match:
                    archives.append((int(match.group(1)), urljoin(base_url, a["href"])))
            if archives:
                _, archive_url = max(archives, key=lambda item: item[0])
                soup = BeautifulSoup(await fetcher.get_text(client, archive_url), "html.parser")

            advisories = []
            for a in soup.find_all("a", href=True):
                href, title = a["href"], a.get_text(" ", strip=True)
                code_match = re.search(r"VLCODE=(CIAD-\d{4}-\d+)", href, re.I)
                if code_match:
                    advisories.append((title or f"CERT-In Advisory {code_match.group(1)}",
                                       urljoin(base_url, href)))

            for title, url in _dedupe(advisories)[:max_items]:
                code = sanitize_doc_code("CERTIN", title, url)
                await _ingest_safely(
                    ingest,
                    IngestRequest(doc_code=code, filename=f"{code}.html", regulator="CERT-IN",
                                  title=title, source_url=url),
                    results,
                )

            if not advisories:
                for a in soup.find_all("a", href=True):
                    href, title = a["href"], a.get_text(" ", strip=True)
                    if href.lower().endswith(".pdf"):
                        url = urljoin(base_url, href)
                        code = sanitize_doc_code("CERTIN", title or "CERT_IN_Advisory", url)
                        await _ingest_safely(
                            ingest,
                            IngestRequest(doc_code=code, filename=f"{code}.pdf", regulator="CERT-IN",
                                          title=title or "CERT-In Advisory", source_url=url),
                            results,
                        )
                        if len(results) >= max_items:
                            break

            if not advisories and not results:
                results.append({"event": "NO_PUBLIC_DOCUMENTS", "error": "No public advisory documents were found"})
    except Exception as exc:
        log.warning("CERT-In crawl failed", extra={"error_type": type(exc).__name__})
        results.append({"event": "FAILED", "error": f"Public CERT-In source unavailable ({type(exc).__name__})"})
    return results


async def crawl_iata(fetcher: SourceFetcher, ingest: IngestFn, max_items: int = 1) -> list[dict]:
    """Do not feed non-binding public news into the obligation extraction pipeline."""
    return [{
        "event": "NO_PUBLIC_DOCUMENTS",
        "error": "IATA circulars and standards require member access; public press releases are non-binding and are not ingested as compliance rules.",
    }]


def _dgca_circular_candidates(links: list[dict]) -> list[tuple[str, str]]:
    candidates = []
    for item in links:
        data_url = (item.get("dataUrl") or "").lstrip("/")
        if not data_url.lower().startswith("dynamicpdf/"):
            continue
        attachment_id = data_url.split("/", 1)[1]
        url = urljoin(
            "https://www.dgca.gov.in/digigov-portal/",
            f"Upload?flag=iframeAttachView&attachId={attachment_id}",
        )
        title = item.get("text") or item.get("rowText") or "DGCA Air Transport Circular"
        candidates.append((title, url))
    candidates = _dedupe(candidates)

    def issue_order(candidate: tuple[str, str]) -> tuple[int, int, int]:
        match = re.search(r"\bATC\s*(\d+)\s+of\s+(\d{4})\b", candidate[0], re.I)
        return (1, int(match.group(2)), int(match.group(1))) if match else (0, 0, 0)

    return sorted(candidates, key=issue_order, reverse=True)


async def crawl_dgca(fetcher: SourceFetcher, ingest: IngestFn, max_items: int = 2, page_url: str = DGCA_CAR_PAGE) -> list[dict]:
    """DGCA's portal renders circular links with JavaScript, so it needs Playwright Chromium."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        log.warning("Playwright not installed; DGCA crawl skipped")
        return [{"event": "FAILED", "error": "playwright not installed (pip install playwright && playwright install chromium)"}]

    results: list[dict] = []
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(user_agent=HEADERS["User-Agent"],
                                                    ignore_https_errors=not fetcher.settings.regulator_tls_verify)
                page = await context.new_page()
                await page.goto(page_url, wait_until="networkidle", timeout=30000)
                await page.wait_for_timeout(2000)   # dynamic table rows
                links = await page.eval_on_selector_all(
                    "a", """els => els.map(el => ({
                        text: (el.innerText || '').trim(),
                        href: el.href,
                        dataUrl: el.getAttribute('data-url'),
                        rowText: el.closest('tr')?.innerText || ''
                    }))""")
            finally:
                await browser.close()

        for title, url in _dgca_circular_candidates(links)[:max_items]:
            code = sanitize_doc_code("DGCA", title, url)
            await _ingest_safely(ingest, IngestRequest(doc_code=code, filename=f"{code}.pdf", regulator="DGCA",
                                                       title=title, source_url=url), results)
    except Exception as exc:
        log.warning("DGCA crawl failed", extra={"error_type": type(exc).__name__})
        results.append({"event": "FAILED", "error": f"Public DGCA source unavailable ({type(exc).__name__})"})
    if not results:
        results.append({"event": "NO_PUBLIC_DOCUMENTS", "error": "No public DGCA documents were found"})
    return results


CRAWLERS = {"CERT-IN": crawl_cert_in, "DGCA": crawl_dgca, "IATA": crawl_iata}
