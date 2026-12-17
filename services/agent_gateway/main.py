import logging
from typing import Any

from fastapi import FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPBearer

from .api.http import RequestGuard, error, logger
from .config import Settings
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
            (413, "Input too large"),
            (422, "Invalid request"),
            (429, "Rate limited"),
            (500, "Internal error"),
            (502, "Agent failure"),
            (503, "Busy"),
            (504, "Agent timeout"),
        ]
    }

    @app.post("/api/v1/ask", dependencies=security, responses=errors)
    async def ask(body: AskRequest, request: Request) -> AskResponse:
        """Run one read-only turn. Reuse a conversation ID only within one trusted audience."""
        request.state.request_id = body.request_id
        response = await service.ask(body, "local")
        request.state.metrics = response.metadata.model_dump()
        return response

    @app.post("/api/v1/ask/image", dependencies=security, responses=errors)
    async def ask_image(body: ImageRequest, request: Request) -> AskResponse:
        """Analyze a single base64-encoded PNG or JPEG with a question."""
        return await ask(body, request)

    return app
