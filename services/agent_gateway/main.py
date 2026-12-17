import asyncio
import logging
from typing import Any
from uuid import UUID

from fastapi import FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer

from .api.http import RequestGuard, error, logger
from .config import Settings
from .core.approvals import Challenge, Decision, Flow, current
from .core.models import AskRequest, AskResponse, ImageRequest
from .core.service import Failure, Service
from .providers.base import AgentProvider
from .providers.factory import create_provider
from .sessions.memory import MemoryStore


def create_app(settings: Settings | None = None, provider: AgentProvider | None = None) -> FastAPI:
    cfg = settings or Settings()  # type: ignore[call-arg]
    agent = provider or create_provider(cfg)
    service = Service(cfg, agent, MemoryStore(cfg.session_ttl_seconds, cfg.session_max_count))
    logger.setLevel(cfg.log_level)
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    logger.propagate = False
    app = FastAPI(
        title="AI SRE Assistant Gateway",
        version="0.1.0",
        openapi_url="/openapi.json" if cfg.app_env == "development" else None,
        redirect_slashes=False,
    )
    app.add_middleware(RequestGuard, settings=cfg)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return error(request, 422, "INVALID_REQUEST")

    @app.exception_handler(Failure)
    async def failed(request: Request, exc: Failure):
        return error(request, exc.status, exc.code)

    @app.get("/health/live")
    async def live():
        return {"status": "alive"}

    @app.get("/health/ready")
    async def ready():
        """Local initialization only. Does not call the model."""
        return {"status": "ready"}

    security = [Security(HTTPBearer(auto_error=False))]
    errors: dict[int | str, dict[str, Any]] = {
        code: {"description": name}
        for code, name in [
            (401, "Invalid key"),
            (409, "Approval expired or already used"),
            (413, "Input too large"),
            (422, "Invalid request"),
            (429, "Rate limited"),
            (500, "Internal error"),
            (502, "Agent failure"),
            (503, "Busy"),
            (504, "Agent timeout"),
        ]
    }

    pending: dict[UUID, Flow] = {}

    async def resume(flow: Flow, request: Request) -> AskResponse | JSONResponse:
        response = await flow.wait(pending)
        if isinstance(response, Challenge):
            return JSONResponse(response.model_dump(mode="json"), status_code=202)
        request.state.metrics = response.metadata.model_dump()
        return response

    responses = {**errors, 202: {"model": Challenge, "description": "Waiting for confirmation"}}

    @app.post(
        "/api/v1/approvals", dependencies=security, responses=responses, response_model=AskResponse
    )
    async def decide(body: Decision, request: Request) -> AskResponse | JSONResponse:
        request.state.request_id = body.request_id
        flow = pending.get(body.approval_id)
        if not flow or not flow.decide(body):
            raise Failure(409, "APPROVAL_EXPIRED")
        pending.pop(body.approval_id)
        return await resume(flow, request)

    @app.post("/api/v1/ask", dependencies=security, responses=responses, response_model=AskResponse)
    async def ask(body: AskRequest, request: Request) -> AskResponse | JSONResponse:
        """Run one turn. Configured MCP tools may change resources. Reuse a conversation ID only within one trusted audience."""
        request.state.request_id = body.request_id
        if request.headers.get("X-Telegram-Approvals") == "1":
            flow = Flow(body.request_id, cfg.agent_timeout_seconds)
            token = current.set(flow)
            try:
                flow.task = asyncio.create_task(service.ask(body, "local"))
            finally:
                current.reset(token)
            return await resume(flow, request)
        response = await service.ask(body, "local")
        request.state.metrics = response.metadata.model_dump()
        return response

    @app.post(
        "/api/v1/ask/image", dependencies=security, responses=responses, response_model=AskResponse
    )
    async def ask_image(body: ImageRequest, request: Request) -> AskResponse | JSONResponse:
        """Analyze a single base64-encoded PNG or JPEG with a question."""
        return await ask(body, request)

    return app
