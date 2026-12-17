import json
import logging
from datetime import UTC, datetime
from secrets import compare_digest
from time import monotonic
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from services.shared.images import MAX_ENCODED

from ..config import Settings

MAX_BYTES = 131072
logger = logging.getLogger("sre.gateway")


def error(request: Request, status: int, code: str) -> JSONResponse:
    request.state.error = code
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    return JSONResponse(
        {"request_id": str(request.state.request_id), "status": "error", "error": {"code": code}},
        status_code=status,
        headers=headers,
    )


class RequestGuard:
    """Authenticate and bound the incoming stream before FastAPI parses JSON."""

    def __init__(self, app: ASGIApp, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        start = monotonic()
        request = Request(scope, receive)
        state = request.state
        state.request_id = uuid4()
        correlation = str(uuid4())
        status = 500
        started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                message["headers"].extend(
                    [
                        (b"x-correlation-id", correlation.encode()),
                        (b"x-request-id", str(state.request_id).encode()),
                        (b"cache-control", b"no-store"),
                    ]
                )
            await send(message)

        try:
            auth = request.headers.getlist("authorization")
            scheme, _, token = auth[0].partition(" ") if len(auth) == 1 else ("", "", "")
            expected = self.settings.agent_gateway_api_key.get_secret_value().encode()
            if scheme.lower() != "bearer" or not compare_digest(token.encode("latin1"), expected):
                await error(request, 401, "UNAUTHORIZED")(scope, receive, send_with_id)
                return
            limit = MAX_BYTES + (MAX_ENCODED if scope["path"] == "/api/v1/ask/image" else 0)
            body = bytearray()
            async for data in request.stream():
                if len(body) + len(data) > limit:
                    await error(request, 413, "INPUT_TOO_LARGE")(scope, receive, send_with_id)
                    return
                body.extend(data)

            consumed = False

            async def replay() -> Message:
                nonlocal consumed
                if consumed:
                    return await receive()
                consumed = True
                chunk = bytes(body)
                body.clear()
                return {"type": "http.request", "body": chunk, "more_body": False}

            await self.app(scope, replay, send_with_id)
        except ClientDisconnect:
            state.error = "CLIENT_DISCONNECTED"
            status = 499
        except Exception:
            if started:
                raise
            await error(request, 500, "INTERNAL_ERROR")(scope, receive, send_with_id)
        finally:
            record = {
                "timestamp": datetime.now(UTC).isoformat(),
                "request_id": str(state.request_id),
                "correlation_id": correlation,
                "provider": self.settings.agent_provider,
                "duration_seconds": round(monotonic() - start, 3),
                "status": status,
                "error_type": getattr(state, "error", None),
                **getattr(state, "metrics", {}),
            }
            logger.log(logging.ERROR if status >= 500 else logging.INFO, json.dumps(record))
