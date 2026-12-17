import asyncio
import json
import logging
import re
from collections import OrderedDict
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import (
    BotFullInfo,
    BufferedInputFile,
    CallbackQuery,
    LinkPreviewOptions,
    Message,
    MessageEntity,
    ReplyParameters,
    Update,
)

from services.shared.limits import RateLimit
from services.shared.redaction import redact

from .approvals import Buttons
from .config import BotSettings
from .formatting import format_answer
from .gateway import Gateway, GatewayError
from .messages import question
from .photos import attachment, download

logger = logging.getLogger("sre.telegram")
PREVIEW = LinkPreviewOptions(is_disabled=True)
HELP = "/ask — Ask the assistant | پرسش از دستیار\n/mcps — MCP inventory | فهرست ابزارها\nSend a screenshot or use /ask. Use /photo for an image result.\nاسکرین‌شات رو با سوالت بفرست. برای دریافت عکس از /photo استفاده کن."
ERRORS = {
    401: ("Gateway authentication failed.", "احراز هویت سرویس ناموفق بود."),
    409: (
        "Confirmation expired. Check current state.",
        "مهلت تأیید تمام شد. وضعیت فعلی رو بررسی کن.",
    ),
    413: ("Message too long.", "پیام بیش از حد طولانی است."),
    429: ("Please wait before retrying.", "کمی صبر کن و دوباره امتحان کن."),
    503: ("Busy. Please try again later.", "سرویس مشغول است. کمی بعد دوباره امتحان کن."),
    504: ("Request timed out.", "زمان پاسخ‌گویی تمام شد."),
    502: (
        "Analysis unavailable. Please try later.",
        "تحلیل در دسترس نیست. کمی بعد دوباره امتحان کن.",
    ),
}


class Assistant:
    def __init__(self, cfg: BotSettings, me: BotFullInfo, gateway: Gateway):
        self.buttons = Buttons()
        self.inflight = 0
        self.cfg = cfg
        self.me = me
        self.gateway = gateway
        self.seen: OrderedDict[int, None] = OrderedDict()
        self.references: OrderedDict[tuple[str, int], int] = OrderedDict()
        self.rates: dict[int, RateLimit] = {}

    async def handle(self, message: Message, event_update: Update, bot: Bot) -> None:
        user = message.from_user
        chat = message.chat
        if (
            not user
            or user.is_bot
            or message.sender_chat
            or message.via_bot
            or user.id not in self.cfg.telegram_allowed_user_ids
            or chat.id not in self.cfg.telegram_allowed_chat_ids
            or chat.type not in {"private", "group", "supergroup"}
        ):
            return
        text = question(message, self.me)
        if text is None or event_update.update_id in self.seen:
            return
        self.seen[event_update.update_id] = None
        if len(self.seen) > 4096:
            self.seen.popitem(last=False)
        if user.id not in self.rates:
            self.rates[user.id] = RateLimit(self.cfg.telegram_rate_limit, 60)
        if not self.rates[user.id].admit():
            return

        request_id = uuid4()
        start = monotonic()
        status = "success"
        topic = message.message_thread_id if message.is_topic_message else None
        scope = f"telegram:{self.me.id}:{chat.id}:{user.id}:{topic or 0}"
        reply = message.reply_to_message
        command = (message.text or message.caption or "").strip().split("@", 1)[0].split()
        action = command[0].lower() if command else ""
        want_image = action == "/photo"
        media = attachment(message) or attachment(reply)
        if action == "/mcps":
            media = None
            reply = None
        if media and not text and action not in {"/help", "/start"}:
            text = (
                "این تصویر را تحلیل کن و شواهد و قدم‌های بعدی را توضیح بده."
                if user.language_code in {None, "fa"}
                else "Analyze the image and explain the evidence and next steps."
            )
        language = int(bool(re.search(r"[\u0600-\u06ff]", text)))
        if action == "/mcps":
            language = int(user.language_code in {None, "fa"})
        root = 0 if chat.type == "private" else message.message_id
        if reply:
            root = reply.message_id
            if reply.from_user and reply.from_user.id == self.me.id:
                root = self.references.get((scope, reply.message_id), reply.message_id)
            elif text and (reply.text or reply.caption):
                text = json.dumps(
                    {
                        "question": redact(text),
                        "quoted_message": redact(reply.text or reply.caption or ""),
                    },
                    ensure_ascii=False,
                )
        text = redact(text.replace(self.cfg.telegram_bot_token.get_secret_value(), "[REDACTED]"))

        def remember(mid: int) -> None:
            self.references[(scope, mid)] = root
            if len(self.references) > 4096:
                self.references.popitem(last=False)

        async def send(value: str, entities: list[MessageEntity] | None = None) -> Message:
            sent = await bot.send_message(
                chat_id=chat.id,
                text=value,
                entities=entities,
                parse_mode=None,
                message_thread_id=topic,
                reply_parameters=ReplyParameters(
                    message_id=message.message_id, allow_sending_without_reply=False
                ),
                link_preview_options=PREVIEW,
                protect_content=True,
            )
            remember(sent.message_id)
            return sent

        acquired = False
        try:
            if not text:
                await send(HELP)
                return
            if len(text) > self.cfg.telegram_max_input_chars:
                status = "input_too_large"
                await send(ERRORS[413][language])
                return
            # Keep one polling slot free for callback queries even at capacity.
            if self.inflight >= self.cfg.telegram_max_concurrent_requests:
                status = "busy"
                await send(ERRORS[503][language])
                return
            self.inflight += 1
            acquired = True
            waiting = await send(("Checking…", "در حال بررسی…")[language])
            output = None
            try:
                encoded = await download(bot, media) if media else None
                answer, output = await self.gateway.ask(
                    text,
                    f"{scope}:{root}",
                    request_id,
                    encoded,
                    want_image,
                    confirm=lambda data: self.buttons.confirm(
                        bot, chat.id, waiting.message_id, user.id, language, data
                    ),
                    language="fa" if language else "en" if re.search("[a-zA-Z]", text) else None,
                )
                if want_image and not output:
                    answer += (
                        "\n\n" + ("No image was returned.", "تصویری از ابزار دریافت نشد.")[language]
                    )
            except ValueError:
                status = "invalid_image"
                answer = (
                    "Send a valid PNG or JPEG up to 5 MiB and 12 MP.",
                    "یک عکس PNG یا JPEG معتبر تا ۵ مگابایت و ۱۲ مگاپیکسل بفرست.",
                )[language]
            except GatewayError as exc:
                status = f"gateway_{exc.status}"
                answer = ERRORS.get(exc.status, ERRORS[502])[language]
            parts = format_answer(redact(answer))
            first = next(parts)
            try:
                await bot.edit_message_text(
                    chat_id=chat.id,
                    message_id=waiting.message_id,
                    text=first.text,
                    entities=first.entities,
                    parse_mode=None,
                    link_preview_options=PREVIEW,
                )
            except TelegramRetryAfter as exc:
                await asyncio.sleep(min(exc.retry_after, 30))
                await send(first.text)
            except TelegramAPIError:
                await send(first.text)
            for part in parts:
                await asyncio.sleep(1.05)
                await send(part.text, part.entities)
            if output:
                photo = BufferedInputFile(
                    output, filename="result.png" if output.startswith(b"\x89PNG") else "result.jpg"
                )
                params = ReplyParameters(
                    message_id=message.message_id, allow_sending_without_reply=False
                )
                try:
                    sent = await bot.send_photo(
                        chat_id=chat.id,
                        photo=photo,
                        message_thread_id=topic,
                        protect_content=True,
                        reply_parameters=params,
                    )
                except TelegramBadRequest:
                    sent = await bot.send_document(
                        chat_id=chat.id,
                        document=photo,
                        message_thread_id=topic,
                        protect_content=True,
                        reply_parameters=params,
                    )
                remember(sent.message_id)
        except (TelegramAPIError, TimeoutError) as exc:
            status = type(exc).__name__
        finally:
            if acquired:
                self.inflight -= 1
            logger.info(
                json.dumps(
                    {
                        "timestamp": datetime.now(UTC).isoformat(),
                        "request_id": str(request_id),
                        "status": status,
                        "duration_seconds": round(monotonic() - start, 3),
                    }
                )
            )


def router(assistant: Assistant) -> Router:
    routes = Router()

    async def approval_callback(query: CallbackQuery) -> bool:
        return bool(re.fullmatch(r"mcp:[yn]:[a-zA-Z0-9_-]+", query.data or ""))

    routes.callback_query.register(assistant.buttons.callback, approval_callback)
    routes.message.register(assistant.handle)
    return routes
