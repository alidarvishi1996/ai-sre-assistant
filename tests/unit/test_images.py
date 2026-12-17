from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image, PngImagePlugin

from services.agent_gateway.providers.codex_worker import output_image
from services.shared.images import MAX_IMAGE, clean_image, decode_image, encode_image
from services.telegram_bot.photos import LimitedBuffer


def test_invalid_files():
    for value in (b"text", b"\x89PNG", b"a" * (MAX_IMAGE + 1)):
        with pytest.raises(ValueError):
            clean_image(value)
    with pytest.raises(ValueError):
        LimitedBuffer().write(b"x" * (MAX_IMAGE + 1))
    with pytest.raises(ValueError):
        decode_image("https://example.com/image.jpg")


def test_metadata_and_event():
    out = BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("author", "sensitive")
    Image.new("RGB", (320, 200)).save(out, "PNG", pnginfo=meta)
    encoded = encode_image(out.getvalue())
    assert b"sensitive" not in decode_image(encoded)
    event = SimpleNamespace(
        type="mcpToolCall",
        status=SimpleNamespace(value="completed"),
        error=None,
        result=SimpleNamespace(content=[{"type": "image", "data": encoded}]),
    )
    turn = SimpleNamespace(items=[SimpleNamespace(root=event)])
    assert output_image(turn) == encoded
    event.error = "failed"
    assert output_image(turn) is None
    turn.items[0].root = SimpleNamespace(
        type="imageGeneration", status="completed", failure=None, result=encoded
    )
    assert output_image(turn) == encoded
