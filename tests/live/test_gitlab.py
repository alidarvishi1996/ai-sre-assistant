"""Opt-in loopback HTTP test. Never include private response bodies in assertions."""

import asyncio
import os
import secrets
import socket

import httpx
import pytest
import uvicorn

from services.agent_gateway.config import Settings
from services.agent_gateway.main import create_app
from services.agent_gateway.providers.codex import CodexProvider

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.getenv("RUN_LIVE_TESTS") != "true", reason="live access disabled"),
]


async def test_real_list():
    key = secrets.token_urlsafe(32)
    cfg = Settings(agent_gateway_api_key=key)
    agent = CodexProvider(cfg)
    agent.worker_module = "tests.live.verify"
    app = create_app(cfg, agent)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
        serving = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    await asyncio.sleep(0.02)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",
                trust_env=False,
                timeout=cfg.agent_timeout_seconds + 10,
            ) as client:
                marker = secrets.token_hex(8)
                response = await client.post(
                    "/api/v1/ask",
                    headers={"Authorization": "Bearer " + key},
                    json={
                        "conversation_id": "live-check",
                        "language": "fa",
                        "message": f"Reference label {marker}. تمام پروژه‌های GitLab من را لیست کن. مسیر کامل هر پروژه را دقیقاً همان‌طور که در fullPath آمده بنویس. تمام صفحات و پروژه‌های آرشیوی را هم لحاظ کن.",
                    },
                )
                assert response.status_code == 200
                metadata = response.json()["metadata"]
                assert metadata["tools_used"] == ["gitlab.list_projects"]
                assert metadata["failed_tool_calls"] == 0
                assert metadata["tool_calls_count"] > 0
                assert bool(response.json()["answer"].strip())
                agent.worker_module = CodexProvider.worker_module
                followup = await client.post(
                    "/api/v1/ask",
                    headers={"Authorization": "Bearer " + key},
                    json={
                        "conversation_id": "live-check",
                        "language": "en",
                        "message": "Return only the reference label from my previous question.",
                    },
                )
                assert followup.status_code == 200
                matched = marker in followup.json()["answer"]
                assert matched
        finally:
            server.should_exit = True
            await serving
