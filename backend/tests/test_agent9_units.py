import asyncio
from types import SimpleNamespace

from services import data_discovery_ai_validator
from settings import Settings


def test_gpt5_data_discovery_validation_uses_small_completion_limit(monkeypatch):
    observed = {}

    class _Chat:
        async def create(self, **kwargs):
            observed.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content='{"confirmed":true}'))],
            )

    monkeypatch.setattr(
        data_discovery_ai_validator,
        "get_openai_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=_Chat())),
    )

    result = asyncio.run(data_discovery_ai_validator.validate_field(
        Settings(azure_openai_deployment="gpt-5-nano"),
        "POSTGRESQL",
        "email_address",
        ["Personal Data"],
    ))

    assert result == "CONFIRMED"
    assert observed["max_completion_tokens"] == 80
    assert observed["reasoning_effort"] == "low"
    assert "max_tokens" not in observed and "temperature" not in observed
