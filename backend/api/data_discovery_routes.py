from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from agents.data_discovery_agent import DataDiscoveryAgent
from database import get_session
from schemas.data_discovery_schemas import (
    Classification, DataDiscoveryDashboardOut, DataDiscoveryFindingOut, DataDiscoveryReportOut,
    DataDiscoveryScanOut, DataDiscoveryScanRequest, RiskLevel,
)
from settings import Settings, get_settings

router = APIRouter(prefix="/api/data-discovery", tags=["Agent 10 - Personal Data Discovery"])


def get_data_discovery_agent(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> DataDiscoveryAgent:
    return DataDiscoveryAgent(session, settings)


@router.post("/scan", response_model=DataDiscoveryScanOut)
async def scan_sources(
    request: DataDiscoveryScanRequest,
    agent: DataDiscoveryAgent = Depends(get_data_discovery_agent),
):
    return await agent.scan(request)


@router.get("/reports", response_model=list[DataDiscoveryReportOut])
async def reports(
    limit: int = Query(100, ge=1, le=500),
    agent: DataDiscoveryAgent = Depends(get_data_discovery_agent),
):
    return await agent.reports(limit)


@router.get("/findings", response_model=list[DataDiscoveryFindingOut])
async def findings(
    scan_id: int | None = Query(None, gt=0),
    source: str | None = Query(None, min_length=1, max_length=500),
    classification: Classification | None = Query(None),
    risk: RiskLevel | None = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    agent: DataDiscoveryAgent = Depends(get_data_discovery_agent),
):
    return await agent.findings(scan_id, source, classification, risk, limit)


@router.get("/dashboard", response_model=DataDiscoveryDashboardOut)
async def dashboard(agent: DataDiscoveryAgent = Depends(get_data_discovery_agent)):
    return await agent.dashboard()
