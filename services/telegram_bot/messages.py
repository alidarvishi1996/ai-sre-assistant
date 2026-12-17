import re
from collections.abc import Iterator

from aiogram.types import BotFullInfo, Message

from .photos import attachment


def question(message: Message, bot: BotFullInfo) -> str | None:
    text = (message.text or message.caption or "").strip()
    if not text and attachment(message) and message.chat.type == "private":
        return ""
    if not text or not bot.username:
        return None
    name = re.escape(bot.username)
    mention = re.compile(rf"(?<![\w@])@{name}(?!\w)", re.IGNORECASE)
    reply = message.reply_to_message
    own = reply and reply.from_user and reply.from_user.id == bot.id
    if text.startswith("/"):
        match = re.fullmatch(
            rf"/(ask|photo|start|help|mcps|apply)(?:@{name})?(?:\s+(.*))?",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        if not match:
            return None
        if match[1].lower() == "mcps":
            return "/mcps" if not match[2] else None
        if match[1].lower() in {"start", "help"}:
            return ""
        text = match[2] or ""
    elif message.chat.type != "private" and not own and not mention.search(text):
        return None
    return mention.sub("", text).strip()


def chunks(text: str, limit: int = 4000) -> Iterator[str]:
    """Bound each plain-text message in UTF-16 units, including astral characters."""
    start = used = 0
    for i, char in enumerate(text):
        size = 2 if ord(char) > 0xFFFF else 1
        if used + size > limit:
            yield text[start:i]
            start = i
            used = 0
        used += size
    if start < len(text):
        yield text[start:]
