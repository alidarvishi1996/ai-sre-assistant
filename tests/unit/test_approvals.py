import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from services.agent_gateway.core.approvals import Decision, Flow
from services.agent_gateway.providers.approval import ApprovalHandler, targets
from services.telegram_bot.approvals import Buttons


def test_manifest_summary_excludes_body():
    text = """apiVersion: v1
kind: Pod
metadata: {namespace: testing, name: demo}
spec:
  env: private
---
kind: Namespace
metadata: {name: other}
"""
    assert targets("resources_create_or_update", {"resource": text}) == [
        "Pod  ·  testing/demo",
        "Namespace  ·  other",
    ]
    assert targets("pods_delete", {"name": "web", "namespace": "test"}) == ["Pod  ·  test/web"]


def test_unknown_target_denied_and_other_server_unaffected():
    fallback = Mock(return_value={})
    handler = ApprovalHandler(fallback)
    data = {
        "mode": "form",
        "serverName": "kubernetes",
        "_meta": {
            "codex_approval_kind": "mcp_tool_call",
            "tool_name": "resources_delete",
            "tool_params": {"name": "bad\nname", "kind": "Pod"},
        },
    }
    assert handler("mcpServer/elicitation/request", data)["action"] == "decline"
    fallback.assert_not_called()
    data["serverName"] = "other"
    handler("mcpServer/elicitation/request", data)
    fallback.assert_called_once()


async def test_expired_flow():
    flow = Flow(uuid4(), 1)
    assert not await flow.confirm("resources_delete", ["Namespace  ·  demo"])


async def test_multiple_calls_have_separate_decisions():
    from services.agent_gateway.core.service import Failure

    flow = Flow(uuid4(), 120)
    pending = {}

    async def work():
        assert await flow.confirm("resources_delete", ["first"])
        assert not await flow.confirm("resources_delete", ["second"])
        raise Failure(502, "test")

    flow.task = asyncio.create_task(work())
    for name in ("first", "second"):
        challenge = await flow.wait(pending)
        assert challenge.targets == [name]
        decision = Decision(
            request_id=uuid4(), approval_id=challenge.approval_id, approve=name == "first"
        )
        assert not flow.decide(decision)
        decision.request_id = flow.request_id
        assert flow.decide(decision)
        assert not flow.decide(decision)
    with pytest.raises(Failure):
        await flow.wait(pending)
    assert not pending


async def test_button_timeout_cleans_up():
    buttons = Buttons()
    bot = AsyncMock()
    assert not await buttons.confirm(
        bot,
        1,
        2,
        3,
        1,
        {"tool": "resources_create_or_update", "targets": ["Pod  ·  test/web"], "seconds": 0.01},
    )
    assert not buttons.active
    assert bot.edit_message_text.await_args.kwargs["reply_markup"] is None
