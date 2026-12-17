"""Handle one Telegram attachment in memory after authorization and throttling."""

import asyncio
from io import BytesIO

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Document, Message, PhotoSize

from services.shared.images import MAX_IMAGE, encode_image


class LimitedBuffer(BytesIO):
    def write(self, data, /) -> int:
        if self.tell() + len(data) > MAX_IMAGE:
            raise ValueError("Attachment exceeds limit")
        return super().write(data)


def attachment(message: Message | None) -> PhotoSize | Document | None:
    if message:
        if message.photo:
            return max(message.photo, key=lambda size: size.width * size.height)
        if message.document and message.document.mime_type in {"image/jpeg", "image/png"}:
            return message.document
    return None


async def download(bot: Bot, media: PhotoSize | Document) -> str:
    if media.file_size and media.file_size > MAX_IMAGE:
        raise ValueError("Attachment exceeds limit")
    try:
        with LimitedBuffer() as buf:
            async with asyncio.timeout(30):
                await bot.download(media.file_id, destination=buf)
            return await asyncio.to_thread(encode_image, buf.getvalue())
    except (TelegramAPIError, TimeoutError, OSError) as exc:
        raise ValueError("Cannot download attachment") from exc
