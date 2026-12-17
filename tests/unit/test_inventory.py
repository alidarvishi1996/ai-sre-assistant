import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.agent_gateway.providers import codex_worker as worker
from services.agent_gateway.providers.inventory import DiscoveryError, classify, report


def test_inventory_states():
    assert "No servers" in report({}, "en")
    text = report({"a": set(), "b": DiscoveryError.UNKNOWN, "c": {"custom.tool", "change"}}, "en")
    assert "No tools" in text and "Discovery failed" in text
    assert "custom.tool" in text and "change" in text and "read-only" not in text


@pytest.mark.parametrize("question", ["/mcps", "create namespace demo", "/apply test"])
async def test_native_config_is_authoritative(tmp_path, monkeypatch, question):
    sdk = MagicMock()
    monkeypatch.setattr(worker, "AsyncCodex", sdk)
    monkeypatch.setattr(worker, "discover", AsyncMock(return_value={"any": {"new_write_tool"}}))
    client = sdk.return_value.__aenter__.return_value
    client._client.thread_start = AsyncMock()
    thread = MagicMock()
    thread.turn = AsyncMock()
    monkeypatch.setattr(worker, "AsyncThread", MagicMock(return_value=thread))
    monkeypatch.setattr(worker, "collect", lambda _: worker.AgentResult(answer="ok"))
    prompt = json.dumps({"question": question, "language": "fa", "history": ["context"]})
    result = await worker.run(str(tmp_path), "test", prompt)
    sdk.assert_called_once()
    flags = sdk.call_args.args[0].launch_args_override
    assert not any("mcp_servers" in flag or "approval" in flag for flag in flags)
    params = client._client.thread_start.await_args.args[0]
    assert params.approval_policy is None and params.approvals_reviewer is None
    if question == "/mcps":
        thread.turn.assert_not_called()
        assert "new_write_tool" in result.answer
    else:
        sent = json.loads(thread.turn.await_args.args[0])
        assert sent["mcp_inventory"] == {"any": ["new_write_tool"]}
        assert sent["history"] == ["context"]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("OAuth request failed: HTTP 429 Too Many Requests", DiscoveryError.RATE_LIMITED),
        ("HTTP 401 Unauthorized", DiscoveryError.AUTH),
        ("403 Forbidden", DiscoveryError.FORBIDDEN),
        ("connection timed out", DiscoveryError.TIMEOUT),
        ("failed: identifier 14291", DiscoveryError.UNKNOWN),
    ],
)
def test_error_categories(message, expected):
    assert classify(message) == expected


async def test_failed_server_preserves_other_tools_and_hides_raw_error(tmp_path, monkeypatch):
    client = MagicMock()
    server = MagicMock(tools_error="OAuth request failed: 429 private-key")
    server.name = "example"
    other = MagicMock(tools_error=None)
    other.name = "other"
    tool = MagicMock()
    tool.name = "read"
    other.tools = {"read": tool}
    client._client.request = AsyncMock(
        return_value=MagicMock(data=[server, other], next_cursor=None)
    )
    inventory = await worker.discover(client, "thread")
    assert inventory == {"example": DiscoveryError.RATE_LIMITED, "other": {"read"}}
    text = report(inventory, "fa")
    assert "صبر" in text and "read" in text and "private-key" not in text
    sdk = MagicMock()
    sdk.return_value.__aenter__.return_value = client
    client._client.thread_start = AsyncMock()
    monkeypatch.setattr(worker, "AsyncCodex", sdk)
    thread = MagicMock(turn=AsyncMock())
    monkeypatch.setattr(worker, "AsyncThread", MagicMock(return_value=thread))
    monkeypatch.setattr(worker, "collect", lambda _: worker.AgentResult(answer="ok"))
    await worker.run(
        str(tmp_path), "test", json.dumps({"question": "list projects", "language": "fa"})
    )
    sent = thread.turn.await_args.args[0]
    assert "private-key" not in sent
    assert json.loads(sent)["mcp_inventory"]["example"] == {"error": "rate_limited"}
