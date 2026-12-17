"""Long polling entry point. Never log upstream URLs, exceptions or message bodies."""

import argparse
import asyncio
import logging
import sys

import httpx
from aiogram import Bot, Dispatcher
from aiogram.types import Message

from .config import BotSettings
from .gateway import Gateway
from .handler import Assistant, logger, router


async def show_ids(message: Message) -> None:
    user = message.from_user
    if (
        user
        and not user.is_bot
        and not message.sender_chat
        and (message.text or "").split("@")[0] == "/id"
    ):
        print(f"user_id={user.id} chat_id={message.chat.id}", flush=True)


async def run(ids: bool, check: bool) -> None:
    cfg = BotSettings()  # type: ignore[call-arg]
    async with (
        Bot(token=cfg.telegram_bot_token.get_secret_value()) as bot,
        httpx.AsyncClient(trust_env=False) as http,
    ):
        me = await bot.get_me()
        if check:
            base = str(cfg.agent_gateway_url).rstrip("/")
            response = await http.get(base + "/health/ready")
            response.raise_for_status()
            # Exercise authentication without sending a billable agent turn.
            response = await http.post(
                base + "/api/v1/ask",
                headers={"Authorization": "Bearer " + cfg.agent_gateway_api_key.get_secret_value()},
                json={},
            )
            if (
                response.status_code != 422
                or response.json().get("error", {}).get("code") != "INVALID_REQUEST"
            ):
                raise RuntimeError("Gateway check failed")
            print("Telegram login and gateway authentication OK")
            return
        if (await bot.get_webhook_info()).url:
            raise RuntimeError("Webhook active")
        dp = Dispatcher()
        if ids:
            print("ID discovery only. Send /id and stop with Ctrl+C.", flush=True)
            dp.message.register(show_ids)
        else:
            if not cfg.telegram_allowed_user_ids or not cfg.telegram_allowed_chat_ids:
                raise ValueError("Both allowlists are required")
            dp.include_router(router(Assistant(cfg, me, Gateway(http, cfg))))
            print("Polling for authorized messages.", flush=True)
        await dp.start_polling(
            bot,
            allowed_updates=["message"] if ids else ["message", "callback_query"],
            tasks_concurrency_limit=cfg.telegram_max_concurrent_requests + 1,
            tasks_shutdown_timeout=10,
            close_bot_session=False,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--ids", action="store_true", help="Print numeric IDs for /id locally")
    modes.add_argument("--check", action="store_true", help="Check Telegram login and gateway key")
    options = parser.parse_args()
    logging.getLogger("aiogram").addHandler(logging.NullHandler())
    logging.getLogger("aiogram").propagate = False
    logger.setLevel(logging.INFO)
    logger.addHandler(logging.StreamHandler())
    try:
        asyncio.run(run(options.ids, options.check))
    except Exception as exc:  # noqa: BLE001 - prevent tokens and HTTP details reaching stderr
        print(
            f"Bot startup failed ({type(exc).__name__}). Check .env.telegram, allowlists, "
            "gateway key, network and webhook settings.",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
