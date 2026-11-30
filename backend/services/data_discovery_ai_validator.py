from __future__ import annotations

import json

from services.openai_client import get_openai_client
from settings import Settings


async def validate_field(
    settings: Settings,
    source_type: str,
    column_name: str,
    candidate_types: list[str],
) -> str:
    client = get_openai_client()
    messages = [
        {
            "role": "system",
            "content": (
                "Validate whether the provided field metadata is semantically compatible with the "
                "candidate data types. The values themselves are deliberately not provided. Return "
                'JSON only: {"confirmed": true} or {"confirmed": false}. Do not infer actual records.'
            ),
        },
        {
            "role": "user",
            "content": json.dumps({
                "source_type": source_type,
                "column_name": column_name,
                "candidate_types": candidate_types,
            }),
        },
    ]
    if settings.azure_openai_deployment.lower().startswith("gpt-5"):
        response = await client.chat.completions.create(
            model=settings.azure_openai_deployment,
            max_completion_tokens=80,
            reasoning_effort="low",
            response_format={"type": "json_object"},
            messages=messages,
        )
    else:
        response = await client.chat.completions.create(
            model=settings.azure_openai_deployment,
            temperature=0,
            max_tokens=40,
            response_format={"type": "json_object"},
            messages=messages,
        )
    content = response.choices[0].message.content or "{}"
    result = json.loads(content)
    return "CONFIRMED" if result.get("confirmed") is True else "UNCERTAIN"
