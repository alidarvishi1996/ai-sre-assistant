import asyncio
from time import monotonic

from services.shared.images import decode_image, encode_image

from ..config import Settings
from ..providers.base import AgentProvider
from ..security.limits import RateLimit
from ..security.redaction import redact
from ..sessions.base import Key, SessionStore
from .models import AskRequest, AskResponse, ImageRequest, Metadata
from .prompts import build_prompt


class Failure(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


class Service:
    def __init__(self, settings: Settings, provider: AgentProvider, store: SessionStore):
        self.settings = settings
        self.provider = provider
        self.store = store
        self.active: set[Key] = set()
        self.rate = RateLimit(settings.rate_limit_requests, settings.rate_limit_window_seconds)

    async def ask(self, request: AskRequest, client: str) -> AskResponse:
        start = monotonic()
        cfg = self.settings
        key = (client, cfg.agent_provider, request.conversation_id)
        if len(request.message) > cfg.agent_max_input_chars:
            raise Failure(413, "INPUT_TOO_LARGE")
        if not self.rate.admit():
            raise Failure(429, "RATE_LIMITED")
        if key in self.active or len(self.active) >= cfg.agent_max_concurrent_requests:
            raise Failure(503, "BUSY")
        self.active.add(key)
        try:
            history = self.store.get(key)
            key_value = cfg.agent_gateway_api_key.get_secret_value()
            request = request.model_copy(
                update={"message": redact(request.message.replace(key_value, "[REDACTED]"))}
            )
            image_url = None
            if isinstance(request, ImageRequest):
                try:
                    encoded = await asyncio.to_thread(
                        lambda: encode_image(decode_image(request.image_base64))
                    )
                except ValueError:
                    raise Failure(422, "INVALID_IMAGE") from None
                mime = "png" if encoded.startswith("iVBOR") else "jpeg"
                image_url = f"data:image/{mime};base64,{encoded}"
            prompt = build_prompt(request, history, cfg.default_language, image_url)
            try:
                async with asyncio.timeout(cfg.agent_timeout_seconds):
                    result = await self.provider.execute(prompt)
            except TimeoutError:
                raise Failure(504, "AGENT_TIMEOUT") from None
            except Exception:  # noqa: BLE001 - isolate provider errors
                raise Failure(502, "AGENT_FAILURE") from None
            answer = redact(result.answer.replace(key_value, "[REDACTED]"))
            history.append((request.message[:2000], answer[:4000]))
            self.store.save(key, history)
            metadata = Metadata(
                tool_calls_count=len(result.calls),
                tools_used=sorted({call.name for call in result.calls}),
                failed_tool_calls=sum(not call.success for call in result.calls),
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            return AskResponse(
                request_id=request.request_id,
                provider=cfg.agent_provider,
                duration_seconds=round(monotonic() - start, 3),
                answer=answer,
                image_base64=result.image_base64 if request.return_image else None,
                metadata=metadata,
            )
        finally:
            self.active.discard(key)
