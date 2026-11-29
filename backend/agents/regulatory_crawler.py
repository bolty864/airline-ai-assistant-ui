from __future__ import annotations

import asyncio
import logging

import providers
from agents.factory import build_monitoring_agent
from agents.pipeline import get_pipeline
from database import get_sessionmaker
from services.regulator_profiles import resolve_regulator
from services.scrapers import CRAWLERS
from settings import get_settings

log = logging.getLogger("aerocomply.regulatory_crawler")
_SUCCESS_EVENTS = {"NEW_DOC", "DOC_UPDATED", "DOC_UNCHANGED"}


async def run_regulatory_crawl(regulators: list[str], max_items: int) -> dict:
    targets = []
    for regulator in regulators:
        profile = resolve_regulator(regulator)
        code = profile.code if profile else regulator.strip().upper()
        if code and code not in targets:
            targets.append(code)

    results: dict[str, list[dict]] = {}
    supported_targets = [target for target in targets if target in CRAWLERS]
    if supported_targets:
        async with get_sessionmaker()() as session:
            agent = build_monitoring_agent(session, get_settings())
            pipeline = get_pipeline()

            async def ingest_and_handoff(request):
                result = await agent.ingest(request)
                pipeline.schedule(result.document_id, reason=f"crawl:{result.event}")
                return result

            for regulator in supported_targets:
                crawler = CRAWLERS[regulator]
                results[regulator] = await crawler(providers.source_fetcher(), ingest_and_handoff, max_items)

    supported = set(CRAWLERS)
    processed = sum(
        1 for items in results.values() for item in items if item.get("event") in _SUCCESS_EVENTS
    )
    return {
        "message": "Regulatory crawl completed",
        "targets": targets,
        "not_supported": [target for target in targets if target not in supported],
        "total_processed": processed,
        "ingested_documents": results,
    }


async def regulatory_crawl_loop() -> None:
    settings = get_settings()
    regulators = [item.strip() for item in settings.regulatory_crawl_regulators.split(",") if item.strip()]
    log.info("Regulatory crawl scheduler started", extra={
        "interval_seconds": settings.regulatory_crawl_interval_seconds,
        "regulators": regulators,
    })
    while True:
        try:
            await asyncio.sleep(settings.regulatory_crawl_interval_seconds)
            result = await run_regulatory_crawl(regulators, settings.regulatory_crawl_max_items)
            if result["not_supported"] or any(
                item.get("event") == "FAILED"
                for items in result["ingested_documents"].values()
                for item in items
            ):
                log.warning("Regulatory crawl completed with unsupported sources or failures", extra=result)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Scheduled regulatory crawl failed")
