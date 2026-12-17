"""One real model call behind a simulated Telegram update. No Telegram traffic."""

import os
import secrets
from io import BytesIO
from unittest.mock import AsyncMock

import httpx
import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Update, User
from PIL import Image, ImageDraw, ImageFont

from services.agent_gateway.config import Settings
from services.agent_gateway.main import create_app
from services.telegram_bot.config import BotSettings
from services.telegram_bot.gateway import Gateway
from services.telegram_bot.handler import Assistant, router


@pytest.mark.live
@pytest.mark.parametrize("screenshot", [False, True])
@pytest.mark.skipif(os.getenv("RUN_BOT_LIVE_TEST") != "true", reason="model access disabled")
async def test_bot_to_codex(screenshot):
    marker = str(100000 + secrets.randbelow(900000)) if screenshot else secrets.token_hex(6)
    key = secrets.token_urlsafe(32)
    token = "88:" + secrets.token_urlsafe(30)
    app = create_app(Settings(agent_gateway_api_key=key))
    cfg = BotSettings(
        telegram_bot_token=token,
        agent_gateway_api_key=key,
        telegram_allowed_user_ids=[1],
        telegram_allowed_chat_ids=[1],
        agent_gateway_url="http://127.0.0.1:8000",
    )
    event = Update.model_validate(
        {
            "update_id": 17,
            "message": {
                "message_id": 19,
                "date": 1700000000,
                "chat": {"type": "private", "id": 1},
                "from": {"id": 1, "first_name": "Example", "is_bot": False},
                "text": f"/ask Return only this reference label without tools: {marker}",
            },
        }
    )
    async with (
        Bot(token) as bot,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client,
    ):
        if screenshot:
            image = Image.new("RGB", (800, 170), "white")
            ImageDraw.Draw(image).text(
                (25, 45),
                "STATUS CODE: " + marker,
                font=ImageFont.load_default(size=60),
                fill="black",
            )
            buffer = BytesIO()
            image.save(buffer, "PNG")

            async def simulated_download(file, destination):
                destination.write(buffer.getvalue())

            bot.download = simulated_download
            from aiogram.types import PhotoSize

            event = event.model_copy(
                update={
                    "message": event.message.model_copy(
                        update={
                            "text": None,
                            "caption": "Read the six digits visible in the screenshot. Reply with the digits only.",
                            "photo": [
                                PhotoSize(
                                    file_id="example",
                                    file_unique_id="example",
                                    width=800,
                                    height=170,
                                )
                            ],
                        }
                    )
                }
            )
        bot.send_message = AsyncMock(return_value=event.message)
        bot.edit_message_text = AsyncMock()
        me = User(id=88, is_bot=True, first_name="Example", username="test_bot")
        dp = Dispatcher()
        dp.include_router(router(Assistant(cfg, me, Gateway(client, cfg))))
        await dp.feed_update(bot, event)
        bot.edit_message_text.assert_awaited_once()
        found = marker in bot.edit_message_text.await_args.kwargs["text"]
        assert found
