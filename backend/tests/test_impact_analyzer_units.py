import asyncio
import json
from types import SimpleNamespace

from services.impact_types import ChangeType, DiffEntry, Domain, ImpactContext, ObligationRec
from services.llm_change_analyzer import ChangeAnalyzer
from settings import Settings


def test_gpt5_impact_analysis_uses_configured_completion_limit():
    observed = {}
    payload = {
        "summary": "The requirement is new.",
        "material": True,
        "change_type": ChangeType.NEW,
        "impacted_control_codes": [],
        "impacted_system_codes": [],
        "impacted_teams": [],
        "remediation": [],
        "confidence": 0.8,
    }

    class _Chat:
        async def create(self, **kwargs):
            observed.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
                usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8),
            )

    analyzer = ChangeAnalyzer(
        SimpleNamespace(chat=SimpleNamespace(completions=_Chat())),
        Settings(azure_openai_deployment="gpt-5-nano", impact_max_completion_tokens=1000),
    )
    entry = DiffEntry(
        change_type=ChangeType.NEW,
        domain=Domain.RETENTION,
        old=None,
        new=ObligationRec(text="Retain records for five years.", clause_ref="4.1"),
        key="synthetic",
    )

    result = asyncio.run(analyzer.analyze(entry, ImpactContext(), "TEST", "Synthetic document", None))

    assert result.change_type == ChangeType.NEW
    assert (result.prompt_tokens, result.completion_tokens) == (12, 8)
    assert observed["max_completion_tokens"] == 1000
    assert observed["reasoning_effort"] == "low"
    assert "max_tokens" not in observed and "temperature" not in observed
