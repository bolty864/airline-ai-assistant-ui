import asyncio
import json

import httpx
from openai import APIError

from main import _ai_provider_error


class _DeploymentNotFound(APIError):
    def __init__(self):
        super().__init__("deployment not found", request=httpx.Request("POST", "https://example.test"), body={})
        self.code = "DeploymentNotFound"
        self.status_code = 404


def test_missing_azure_deployment_returns_actionable_502_without_provider_payload():
    response = asyncio.run(_ai_provider_error(None, _DeploymentNotFound()))
    body = json.loads(response.body)

    assert response.status_code == 502
    assert body["error"] == "ai_deployment_not_found"
    assert "Verify the deployment names" in body["detail"]
    assert body["provider_status"] == 404
