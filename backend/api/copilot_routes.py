from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from agents.compliance_copilot_agent import ComplianceCopilotAgent
from database import get_session
from schemas.copilot_schemas import (
    CopilotChatRequest, CopilotChatResponse, CopilotSearchRequest, CopilotSearchResponse,
)
from settings import Settings, get_settings

router = APIRouter(prefix="/api/copilot", tags=["Agent 8 - Compliance Copilot"])


def get_compliance_copilot(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ComplianceCopilotAgent:
    return ComplianceCopilotAgent(session, settings)


@router.post("/chat", response_model=CopilotChatResponse)
async def chat(
    body: CopilotChatRequest,
    agent: ComplianceCopilotAgent = Depends(get_compliance_copilot),
):
    return await agent.chat(body.question)


@router.post("/search", response_model=CopilotSearchResponse)
async def search(
    body: CopilotSearchRequest,
    agent: ComplianceCopilotAgent = Depends(get_compliance_copilot),
):
    return {"results": await agent.search(body.query, body.entity_type, body.limit)}
