import secrets

import pytest

from services.agent_gateway.config import Settings
from services.agent_gateway.core.models import AgentResult, ToolCall


class FakeProvider:
    def __init__(self):
        self.requests = []

    async def execute(self, request):
        self.requests.append(request)
        return AgentResult(
            answer="synthetic answer", calls=[ToolCall(name="mock.read", success=True)]
        )


@pytest.fixture
def fake():
    return FakeProvider()


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    return Settings(
        agent_gateway_api_key=secrets.token_urlsafe(32), agent_provider="mock", codex_home=tmp_path
    )
