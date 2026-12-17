"""One Telegram keyboard per pending tool call, bound to its requester."""

import asyncio
import secrets
from contextlib import suppress
from dataclasses import dataclass
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from services.shared.redaction import redact


@dataclass
class Pending:
    user: int
    chat: int
    message: int
    decision: asyncio.Future[bool]
    fa: int


class Buttons:
    def __init__(self) -> None:
        self.active: dict[str, Pending] = {}

    async def confirm(
        self, bot: Bot, chat: int, message: int, user: int, fa: int, data: dict
    ) -> bool:
        token = secrets.token_urlsafe(16)
        tool = data["tool"]
        delete = tool in {"resources_delete", "pods_delete"}
        title = (
            ("🔴  Confirm deletion", "🔴  تأیید حذف")
            if delete
            else ("🟠  Confirm creation or update", "🟠  تأیید ساخت یا تغییر")
        )[fa]
        question = (
            ("Delete the following?", "مطمئنی می‌خوای موارد زیر حذف بشن؟")
            if delete
            else ("Create or update the following?", "می‌خوای موارد زیر ساخته یا به‌روزرسانی بشن؟")
        )[fa]
        targets = "\n".join(f"<code>{escape(redact(t))}</code>" for t in data["targets"])
        if delete and any(t.lower().startswith("namespace ") for t in data["targets"]):
            targets += (
                "\n\n"
                + (
                    "⚠️ This also deletes resources inside the namespace.",
                    "⚠️ منابع داخل این Namespace هم حذف می‌شن.",
                )[fa]
            )
        seconds = min(data["seconds"], 60)
        timeout = (
            f"Only you can confirm · {seconds}s",
            f"فقط خودت می‌تونی تأیید کنی · {seconds} ثانیه",
        )[fa]
        text = f"<b>{title}</b>\n\n{question}\n{targets}\n\n<code>kubernetes.{escape(tool)}</code>\n⏳ {timeout}"
        yes = (("Delete", "حذف کن") if delete else ("Confirm", "تأیید کن"))[fa]
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text=("🗑 " if delete else "✅ ") + yes,
                        callback_data=f"mcp:y:{token}",
                        style="danger" if delete else "success",
                    ),
                    InlineKeyboardButton(
                        text=("✖ Cancel", "✖ لغو")[fa], callback_data=f"mcp:n:{token}"
                    ),
                ]
            ]
        )
        future: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.active[token] = Pending(user, chat, message, future, fa)
        status = ("⌛ Confirmation expired", "⌛ مهلت تأیید تمام شد")[fa]
        try:
            async with asyncio.timeout(seconds):
                await bot.edit_message_text(
                    chat_id=chat,
                    message_id=message,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=markup,
                )
                decision = await future
                status = (
                    ("✅ Confirmed · Waiting for result…", "✅ تأیید شد · منتظر نتیجه…")
                    if decision
                    else ("✖ Cancelled", "✖ درخواست لغو شد")
                )[fa]
                return decision
        except (TimeoutError, TelegramAPIError):
            return False
        finally:
            self.active.pop(token, None)
            with suppress(TelegramAPIError, TimeoutError):
                async with asyncio.timeout(3):
                    await bot.edit_message_text(
                        chat_id=chat, message_id=message, text=status, reply_markup=None
                    )

    async def callback(self, query: CallbackQuery, bot: Bot) -> None:
        _, choice, token = (query.data or "").split(":", 2)
        pending = self.active.get(token)
        msg = query.message
        if not pending or pending.decision.done():
            answer = "⌛ منقضی شده · Expired"
        elif (
            not isinstance(msg, Message)
            or msg.chat.id != pending.chat
            or msg.message_id != pending.message
            or query.from_user.id != pending.user
        ):
            answer = (
                "Only the requester can decide.",
                "فقط درخواست‌دهنده می‌تونه تأیید یا لغو کنه.",
            )[pending.fa]
        else:
            pending.decision.set_result(choice == "y")
            answer = ("Decision recorded", "انتخابت ثبت شد")[pending.fa]
        with suppress(TelegramAPIError):
            await bot.answer_callback_query(callback_query_id=query.id, text=answer)
