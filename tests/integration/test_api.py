import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient

from services.agent_gateway.core.models import AgentResult
from services.agent_gateway.main import create_app

ASK = "/api/v1/ask"
BODY = {"message": "private question", "conversation_id": "alpha"}


@pytest.fixture
async def api(cfg, fake):
    async with AsyncClient(
        transport=ASGITransport(app=create_app(cfg, fake)),
        base_url="http://local",
        headers={"Authorization": "Bearer " + cfg.agent_gateway_api_key.get_secret_value()},
    ) as client:
        yield client


async def test_auth(api, fake):
    api.headers.clear()
    for headers in [[], [("authorization", "Bearer wrong")], [("authorization", "Bearer x")] * 2]:
        response = await api.post(ASK, headers=headers, content=b"invalid")
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert not fake.requests


async def test_docs_and_health(api, cfg, fake):
    for path in ["/docs", "/redoc", "/health/live", "/health/ready"]:
        assert (await api.get(path)).status_code == 200
    assert (await api.get("/openapi.json")).json()["paths"][ASK]["post"]["security"]
    cfg.app_env = "production"
    assert create_app(cfg, fake).openapi_url is None


@pytest.mark.parametrize(
    "changes",
    [
        {"message": "  "},
        {"conversation_id": "x/y"},
        {"language": "xx"},
        {"provider": "other"},
        {"request_id": "bad"},
    ],
)
async def test_invalid(api, fake, changes):
    res = await api.post(ASK, json=BODY | changes)
    assert res.status_code == 422
    assert "private question" not in res.text
    assert not fake.requests


async def test_limits(api, cfg, fake):
    for message in ["x" * 8001, "x" * 140000]:
        assert (await api.post(ASK, json=BODY | {"message": message})).status_code == 413
    assert not fake.requests
    for _ in range(cfg.rate_limit_requests):
        assert (await api.post(ASK, json=BODY)).status_code == 200
    assert (await api.post(ASK, json=BODY)).status_code == 429


async def test_session_and_telemetry(api, fake):
    for cid in ["one", "two", "one"]:
        res = await api.post(ASK, json=BODY | {"conversation_id": cid})
        assert res.status_code == 200
        assert res.headers["x-request-id"] == res.json()["request_id"]
        assert res.headers["x-correlation-id"]
        assert res.json()["metadata"]["tools_used"] == ["mock.read"]
    histories = [json.loads(r.prompt)["history"] for r in fake.requests]
    assert histories == [[], [], [[BODY["message"], "synthetic answer"]]]


async def test_failure_timeout_and_recovery(api, cfg, fake, monkeypatch):
    async def broken(req):
        raise RuntimeError("sensitive exception")

    async def slow(req):
        await asyncio.sleep(10)

    cfg.agent_timeout_seconds = 0.02
    for implementation, status in [(broken, 502), (slow, 504)]:
        monkeypatch.setattr(fake, "execute", implementation)
        res = await api.post(ASK, json=BODY)
        assert res.status_code == status
        assert "sensitive" not in res.text
    monkeypatch.undo()
    assert (await api.post(ASK, json=BODY)).status_code == 200


async def test_busy_and_redaction(api, cfg, fake, monkeypatch):
    start = asyncio.Event()
    release = asyncio.Event()

    async def blocked(req):
        start.set()
        await release.wait()
        return AgentResult(answer="password=confidential")

    monkeypatch.setattr(fake, "execute", blocked)
    task = asyncio.create_task(api.post(ASK, json=BODY))
    await asyncio.wait_for(start.wait(), 2)
    assert (await api.post(ASK, json=BODY)).status_code == 503
    cfg.agent_max_concurrent_requests = 1
    assert (await api.post(ASK, json=BODY | {"conversation_id": "two"})).status_code == 503
    release.set()
    assert "confidential" not in (await task).text


async def test_safe_completion_log(api, cfg, monkeypatch):
    from services.agent_gateway.api.http import logger

    records = []
    monkeypatch.setattr(logger, "log", lambda level, message: records.append(message))
    response = await api.post(ASK, json=BODY)
    record = json.loads(records[0])
    assert record["correlation_id"] == response.headers["x-correlation-id"]
    assert record["request_id"] == response.json()["request_id"]
    assert record["tool_calls_count"] == 1
    assert record["status"] == 200
    for private in [
        cfg.agent_gateway_api_key.get_secret_value(),
        BODY["message"],
        "synthetic answer",
    ]:
        assert private not in records[0]


async def test_distinct_sessions_can_overlap(api, fake, monkeypatch):
    waiting = asyncio.Barrier(2)

    async def parallel(req):
        await asyncio.wait_for(waiting.wait(), 2)
        return AgentResult(answer="ok")

    monkeypatch.setattr(fake, "execute", parallel)
    responses = await asyncio.gather(
        *(api.post(ASK, json=BODY | {"conversation_id": cid}) for cid in ["a", "b"])
    )
    assert all(r.status_code == 200 for r in responses)


async def test_image_auth_and_validation(api, fake):
    body = BODY | {"image_base64": "https://example.org/private"}
    path = ASK + "/image"
    res = await api.post(path, json=body)
    assert res.status_code == 422
    assert "private" not in res.text
    api.headers.clear()
    assert (await api.post(path, json=body)).status_code == 401
    assert not fake.requests


async def test_exact_key_never_reaches_provider_or_history(api, cfg, fake, monkeypatch):
    from unittest.mock import AsyncMock

    key = cfg.agent_gateway_api_key.get_secret_value()
    execute = AsyncMock(return_value=AgentResult(answer=key))
    monkeypatch.setattr(fake, "execute", execute)
    api.headers["Authorization"] = "bearer " + key
    for message in [key, "continue"]:
        res = await api.post(ASK, json=BODY | {"message": message})
        assert res.status_code == 200
        assert key not in res.text
        assert key not in execute.await_args.args[0].prompt
