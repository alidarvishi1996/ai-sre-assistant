import asyncio
from uuid import UUID

import httpx

from services.shared.images import clean_image, decode_image

from .config import BotSettings


class GatewayError(Exception):
    def __init__(self, status: int):
        self.status = status


class Gateway:
    def __init__(self, http: httpx.AsyncClient, settings: BotSettings):
        self.http = http
        self.settings = settings

    async def ask(
        self,
        message: str,
        conversation: str,
        request_id: UUID,
        image: str | None = None,
        return_image: bool = False,
        language: str | None = None,
    ) -> tuple[str, bytes | None]:
        cfg = self.settings
        payload: dict[str, str | bool] = {
            "message": message,
            "conversation_id": conversation,
            "request_id": str(request_id),
            "return_image": return_image,
        }
        if language:
            payload["language"] = language
        path = "/api/v1/ask"
        if image:
            path += "/image"
            payload["image_base64"] = image
        try:
            async with asyncio.timeout(cfg.telegram_timeout_seconds):
                response = await self.http.post(
                    str(cfg.agent_gateway_url).rstrip("/") + path,
                    headers={
                        "Authorization": "Bearer " + cfg.agent_gateway_api_key.get_secret_value()
                    },
                    json=payload,
                    timeout=cfg.telegram_timeout_seconds,
                    follow_redirects=False,
                )
            if response.status_code != 200:
                raise GatewayError(response.status_code)
            data = response.json()
            if (
                isinstance(data, dict)
                and data.get("status") == "success"
                and data.get("request_id") == str(request_id)
            ):
                answer = data.get("answer")
                if isinstance(answer, str) and answer.strip() and len(answer) <= 100000:
                    output = None
                    if return_image and data.get("image_base64"):
                        output = await asyncio.to_thread(
                            clean_image, decode_image(data["image_base64"])
                        )
                    return answer, output
            raise GatewayError(502)
        except (httpx.TimeoutException, TimeoutError):
            raise GatewayError(504) from None
        except (httpx.HTTPError, ValueError):
            raise GatewayError(502) from None
