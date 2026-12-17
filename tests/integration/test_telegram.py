"""Feed Telegram-shaped updates through aiogram and the real ASGI gateway."""

import json
import secrets
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Update, User
from pydantic import ValidationError

from services.agent_gateway.main import create_app
from services.telegram_bot.config import BotSettings
from services.telegram_bot.gateway import Gateway, GatewayError
from services.telegram_bot.handler import Assistant, router
from services.telegram_bot.main import show_ids
from services.telegram_bot.messages import chunks

ME = User(id=88, is_bot=True, first_name="Test", username="test_bot")


def update(text="hello", uid=1, cid=1, mid=10, topic=None, reply=None, is_bot=False):
    data = {
        "message_id": mid,
        "date": 1700000000,
        "text": text,
        "from": {"id": uid, "is_bot": is_bot, "first_name": "Example"},
        "chat": {"id": cid, "type": "private" if cid > 0 else "supergroup"},
        "message_thread_id": topic,
        "is_topic_message": bool(topic),
        "reply_to_message": reply,
    }
    return Update.model_validate({"update_id": mid, "message": data})


@pytest.fixture
def settings(cfg):
    return BotSettings(
        telegram_bot_token=f"88:{secrets.token_urlsafe(24)}",
        telegram_allowed_user_ids=[1, 2],
        telegram_allowed_chat_ids=[1, -100],
        agent_gateway_api_key=cfg.agent_gateway_api_key,
    )


@pytest.fixture
async def pipeline(cfg, settings, fake):
    async with (
        Bot(settings.telegram_bot_token.get_secret_value()) as bot,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(cfg, fake))) as client,
    ):
        bot.send_message = AsyncMock(return_value=update(mid=90, uid=88, is_bot=True).message)
        bot.edit_message_text = AsyncMock()
        handler = Assistant(settings, ME, Gateway(client, settings))
        dp = Dispatcher()
        dp.include_router(router(handler))

        async def feed(event):
            await dp.feed_update(bot, event)

        yield bot, feed


@pytest.mark.parametrize(
    "event",
    [
        update(uid=3),
        update(cid=2),
        update(is_bot=True),
        update("chat", cid=-100),
        update("@test_bot_extra ask", cid=-100),
        update("foo@test_bot", cid=-100),
        update("/ask@different_bot question", cid=-100),
        update("/other", cid=-100),
    ],
)
async def test_ignore(event, pipeline, fake):
    bot, feed = pipeline
    await feed(event)
    assert not fake.requests
    bot.send_message.assert_not_called()


async def test_private_and_dedup(pipeline, fake):
    bot, feed = pipeline
    event = update("سلام")
    await feed(event)
    await feed(event)
    assert len(fake.requests) == 1
    assert json.loads(fake.requests[0].prompt)["language"] == "fa"
    bot.send_message.assert_awaited_once()
    assert bot.edit_message_text.await_args.kwargs["text"] == "synthetic answer"


async def test_mention_topic_and_caption(pipeline, fake):
    bot, feed = pipeline
    alert = update(None, cid=-100, uid=70, is_bot=True, mid=5).message
    alert = alert.model_copy(update={"caption": "alarm password=private"})
    await feed(update("@TEST_bot check", cid=-100, reply=alert, topic=4))
    payload = json.loads(json.loads(fake.requests[0].prompt)["question"])
    assert payload == {"question": "check", "quoted_message": "alarm [REDACTED]"}
    sent = bot.send_message.await_args.kwargs
    assert sent["message_thread_id"] == 4 and sent["chat_id"] == -100
    assert sent["reply_parameters"].message_id == 10 and sent["protect_content"]


async def test_reply_continuity_and_isolation(pipeline, fake):
    _, feed = pipeline
    await feed(update("/ask@test_bot first", cid=-100, topic=3))
    reply = update("answer", uid=88, mid=90, is_bot=True, cid=-100).message
    for mid, uid, topic in [(11, 1, 3), (12, 2, 3), (13, 1, 4)]:
        await feed(update("next", uid=uid, cid=-100, mid=mid, topic=topic, reply=reply))
    await feed(update("/ask fresh", mid=14, cid=-100, topic=3))
    history = [json.loads(req.prompt)["history"] for req in fake.requests]
    assert history == [[], [["first", "synthetic answer"]], [], [], []]


async def test_no_access_by_default(settings, pipeline, fake):
    _, feed = pipeline
    settings.telegram_allowed_user_ids.clear()
    await feed(update())
    assert not fake.requests


async def test_help_limits_and_rate(settings, pipeline, fake):
    bot, feed = pipeline
    settings.telegram_rate_limit = 2
    settings.telegram_max_input_chars = 3
    await feed(update("/help"))
    await feed(update("too long", mid=11))
    await feed(update("ok", mid=12))
    assert not fake.requests
    assert bot.send_message.await_count == 2


async def test_wrong_gateway_key(settings, pipeline, fake):
    bot, feed = pipeline
    settings.agent_gateway_api_key = settings.telegram_bot_token
    await feed(update())
    assert not fake.requests
    assert "authentication" in bot.edit_message_text.await_args.kwargs["text"]


@pytest.mark.parametrize("status", [429, 502, 503, 504, 200])
async def test_failures(settings, status):
    async def simulate(request):
        if status == 504:
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(status, json={"answer": "untrusted"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(simulate)) as client:
        with pytest.raises(GatewayError) as err:
            await Gateway(client, settings).ask("hello", "id", uuid4())
        assert err.value.status == (502 if status == 200 else status)


def test_split():
    text = "آ" * 3999 + "😀" * 2100 + "end"
    parts = list(chunks(text))
    assert "".join(parts) == text
    assert all(len(part.encode("utf-16-le")) <= 8000 for part in parts)


def test_no_remote_http(settings):
    with pytest.raises(ValidationError):
        BotSettings.model_validate(
            settings.model_dump() | {"agent_gateway_url": "http://example.org"}
        )


async def test_id_mode(capsys):
    await show_ids(update("/id@test_bot", cid=-100).message)
    await show_ids(update("confidential").message)
    assert capsys.readouterr().out == "user_id=1 chat_id=-100\n"


async def test_long_reply_and_secret_masking(pipeline, fake, monkeypatch):
    from services.agent_gateway.core.models import AgentResult

    bot, feed = pipeline
    answer = "x" * 4100 + " password=private"
    monkeypatch.setattr(fake, "execute", AsyncMock(return_value=AgentResult(answer=answer)))
    monkeypatch.setattr("services.telegram_bot.handler.asyncio.sleep", AsyncMock())
    await feed(update())
    first = bot.edit_message_text.await_args.kwargs["text"]
    second = bot.send_message.await_args.kwargs["text"]
    assert first + second == "x" * 4100 + " [REDACTED]"
    assert bot.send_message.await_count == 2


def test_bot_dotenv_and_ids(cfg, monkeypatch):
    from pathlib import Path

    for name in BotSettings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    Path(".env").write_text("AGENT_GATEWAY_API_KEY=" + cfg.agent_gateway_api_key.get_secret_value())
    Path(".env.telegram").write_text(
        "TELEGRAM_BOT_TOKEN=synthetic\nTELEGRAM_ALLOWED_USER_IDS=[100]\nTELEGRAM_ALLOWED_CHAT_IDS=[100,-200]\n"
    )
    loaded = BotSettings()
    assert loaded.telegram_allowed_user_ids == {100}
    assert loaded.telegram_allowed_chat_ids == {100, -200}
    assert loaded.agent_gateway_api_key == cfg.agent_gateway_api_key
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", '["admin"]')
    with pytest.raises(ValidationError):
        BotSettings()


async def test_native_formatting_on_edit_and_send(pipeline, fake, monkeypatch):
    from services.agent_gateway.core.models import AgentResult

    bot, feed = pipeline
    answer = "**" + "a" * 3998 + "**\n\n`more`"
    monkeypatch.setattr(fake, "execute", AsyncMock(return_value=AgentResult(answer=answer)))
    monkeypatch.setattr("services.telegram_bot.handler.asyncio.sleep", AsyncMock())
    await feed(update())
    first = bot.edit_message_text.await_args.kwargs
    second = bot.send_message.await_args.kwargs
    assert first["entities"][0].type == "bold" and first["text"] == "a" * 3998
    assert second["entities"][0].type == "code" and second["text"] == "more"


@pytest.fixture
def screenshot():
    from io import BytesIO

    from PIL import Image

    out = BytesIO()
    Image.new("RGB", (300, 200), "blue").save(out, "PNG")
    return out.getvalue()


def with_photo(event, caption=None):
    from aiogram.types import PhotoSize

    return event.model_copy(
        update={
            "message": event.message.model_copy(
                update={
                    "text": None,
                    "caption": caption,
                    "photo": [
                        PhotoSize(file_id="photo", file_unique_id="photo", width=300, height=200)
                    ],
                }
            )
        }
    )


@pytest.mark.parametrize("caption", [None, "check screenshot"])
async def test_photo(pipeline, fake, screenshot, caption):
    bot, feed = pipeline

    async def download(file, destination):
        destination.write(screenshot)

    bot.download = AsyncMock(side_effect=download)
    await feed(with_photo(update(), caption))
    assert fake.requests[0].image_url.startswith("data:image/png;base64,")
    assert "base64" not in fake.requests[0].prompt
    await feed(update("continue", mid=11))
    assert fake.requests[1].image_url is None
    assert "base64" not in fake.requests[1].prompt


async def test_photo_authorization(pipeline, fake):
    bot, feed = pipeline
    bot.download = AsyncMock()
    await feed(with_photo(update(uid=3)))
    await feed(with_photo(update(cid=-100)))
    bot.download.assert_not_called()
    assert not fake.requests


async def test_photo_reply_and_output(pipeline, fake, monkeypatch, screenshot):
    from services.agent_gateway.core.models import AgentResult
    from services.shared.images import encode_image

    bot, feed = pipeline

    async def download(file, destination):
        destination.write(screenshot)

    bot.download = download
    bot.send_photo = AsyncMock(return_value=update(mid=92).message)
    execute = AsyncMock(
        return_value=AgentResult(answer="done", image_base64=encode_image(screenshot))
    )
    monkeypatch.setattr(fake, "execute", execute)
    reply = with_photo(update(cid=-100, mid=5)).message
    await feed(update("/photo@test_bot graph", cid=-100, topic=7, reply=reply))
    assert execute.await_args.args[0].image_url
    assert execute.await_args.args[0].return_image
    out = bot.send_photo.await_args.kwargs
    assert out["photo"].data.startswith(b"\x89PNG")
    assert out["message_thread_id"] == 7 and out["reply_parameters"].message_id == 10
    assert out["protect_content"]
    await feed(update("hello", mid=20))
    assert bot.send_photo.await_count == 1


async def test_invalid_photo(pipeline, fake):
    bot, feed = pipeline
    bot.download = AsyncMock()
    await feed(with_photo(update()))
    assert not fake.requests
    assert "PNG" in bot.edit_message_text.await_args.kwargs["text"]


async def test_document(pipeline, fake, screenshot):
    from aiogram.types import Document

    bot, feed = pipeline

    async def download(file, destination):
        destination.write(screenshot)

    bot.download = download
    event = update()
    doc = Document(file_id="png", file_unique_id="png", mime_type="image/png")
    await feed(
        event.model_copy(
            update={"message": event.message.model_copy(update={"text": None, "document": doc})}
        )
    )
    assert fake.requests[0].image_url


async def test_mcp_command(pipeline, fake):
    bot, feed = pipeline
    await feed(update("/mcps@other_bot", cid=-100, mid=1))
    await feed(update("/mcps", uid=3, mid=2))
    await feed(update("/mcps extra", mid=3))
    assert not fake.requests
    await feed(update("/mcps@test_bot", cid=-100, mid=4, reply=update("private").message))
    assert len(fake.requests) == 1
    prompt = json.loads(fake.requests[0].prompt)
    assert prompt["question"] == "/mcps"
    assert prompt["language"] == "fa"
    bot.edit_message_text.assert_awaited_once()


async def test_apply_is_an_alias(pipeline, fake):
    _, feed = pipeline
    await feed(update("/apply@other_bot create namespace demo", mid=52))
    assert not fake.requests
    await feed(update("/apply@test_bot create namespace demo", mid=53))
    await feed(update("create namespace demo", mid=54))
    assert len(fake.requests) == 2
    for request in fake.requests:
        assert json.loads(request.prompt)["question"] == "create namespace demo"


@pytest.mark.parametrize("accept", [True, False])
async def test_inline_approval_owner_and_replay(pipeline, fake, settings, accept):
    import asyncio

    from services.agent_gateway.core.approvals import current
    from services.agent_gateway.core.models import AgentResult

    bot, feed = pipeline
    settings.telegram_max_concurrent_requests = 1
    bot.answer_callback_query = AsyncMock()
    ready = asyncio.Event()
    results = []

    async def execute(req):
        flow = current.get()
        assert flow
        results.append(await flow.confirm("resources_delete", ["Namespace  ·  demo"]))
        return AgentResult(answer="final")

    async def edited(**kwargs):
        if kwargs.get("reply_markup"):
            ready.set()

    bot.edit_message_text.side_effect = edited
    fake.execute = execute
    request = asyncio.create_task(feed(update("حذف کن")))
    async with asyncio.timeout(3):
        await ready.wait()
        card = bot.edit_message_text.await_args_list[0].kwargs
        assert "demo" in card["text"] and "حذف" in card["text"]
        buttons = card["reply_markup"].inline_keyboard[0]
        assert buttons[0].style == "danger"
        data = buttons[0 if accept else 1].callback_data
        assert len(data.encode()) <= 64 and "demo" not in data

        def callback(uid, mid=90):
            return Update.model_validate(
                {
                    "update_id": 100 + uid,
                    "callback_query": {
                        "id": "query",
                        "chat_instance": "test",
                        "data": data,
                        "from": {"id": uid, "is_bot": False, "first_name": "test"},
                        "message": update(uid=88, mid=mid, is_bot=True).message,
                    },
                }
            )

        await feed(callback(2))
        await feed(callback(1, 91))
        await feed(update("second", mid=12))
        assert not request.done() and not results
        await feed(callback(1))
        await request
        await feed(callback(1))
        assert "Expired" in bot.answer_callback_query.await_args.kwargs["text"]
        assert results == [accept]
        assert bot.edit_message_text.await_args.kwargs["text"] == "final"
