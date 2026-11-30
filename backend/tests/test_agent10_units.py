import asyncio
from types import SimpleNamespace

from services.repository_health_service import RepositoryHealthService
from settings import Settings


def test_repository_scan_runs_all_checks_and_summarizes_synthetic_statuses(monkeypatch):
    service = RepositoryHealthService(SimpleNamespace(), Settings())
    checks = []

    async def record_check(name):
        checks.append(name)

    async def commit():
        return None

    statuses = [
        SimpleNamespace(issue_type="NONE", recovery_status="HEALTHY"),
        SimpleNamespace(issue_type="FILE_MISSING", recovery_status="FAILED"),
        SimpleNamespace(issue_type="NONE", recovery_status="RECOVERED"),
    ]

    async def list_status(limit):
        assert limit == 1000
        return statuses

    async def scan_regulatory():
        await record_check("regulatory")

    async def scan_enterprise():
        await record_check("enterprise")

    async def scan_published():
        await record_check("published")

    monkeypatch.setattr(service.session, "commit", commit, raising=False)
    monkeypatch.setattr(service, "_scan_regulatory_documents", scan_regulatory)
    monkeypatch.setattr(service, "_scan_enterprise_repository", scan_enterprise)
    monkeypatch.setattr(service, "_scan_published_knowledge", scan_published)
    monkeypatch.setattr(service.repository, "list_status", list_status)

    result = asyncio.run(service.scan())

    assert checks == ["regulatory", "enterprise", "published"]
    assert result == {
        "scanned": 3,
        "healthy": 1,
        "issues_detected": 1,
        "recovered": 1,
        "failed": 1,
        "skipped": False,
        "statuses": statuses,
    }
