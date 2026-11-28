from pydantic import BaseModel, Field


class CopilotChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class CopilotSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    entity_type: str | None = Field(default=None, max_length=100)
    limit: int = Field(default=6, ge=1, le=20)


class CopilotSource(BaseModel):
    entity_type: str
    entity_id: int
    version: str
    regulation: str
    clause: str
    policy: str
    control: str
    confidence: float = Field(ge=0, le=1)


class CopilotChatResponse(BaseModel):
    answer: str
    sources: list[CopilotSource]
    confidence_score: float = Field(ge=0, le=1)


class CopilotSearchResult(BaseModel):
    sources: list[CopilotSource]


class CopilotSearchResponse(BaseModel):
    results: list[CopilotSource]
