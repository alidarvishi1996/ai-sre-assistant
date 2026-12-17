"""Bound image payloads and strip metadata before crossing service boundaries."""

import base64
from io import BytesIO

from PIL import Image, ImageOps

MAX_IMAGE = 5 * 1024 * 1024
MAX_ENCODED = 4 * ((MAX_IMAGE + 2) // 3)


def decode_image(encoded: str) -> bytes:
    if not isinstance(encoded, str) or len(encoded) > MAX_ENCODED:
        raise ValueError("Invalid image size")
    raw = base64.b64decode(encoded, validate=True)
    if not raw or len(raw) > MAX_IMAGE:
        raise ValueError("Invalid image size")
    return raw


def clean_image(raw: bytes) -> bytes:
    if not raw or len(raw) > MAX_IMAGE:
        raise ValueError("Image too large")
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG"]) as source:
            w, h = source.size
            if w * h > 12_000_000 or max(w, h) > 8192 or getattr(source, "is_animated", False):
                raise ValueError("Unsupported dimensions")
            ImageOps.exif_transpose(source, in_place=True)
            image = source.convert("RGBA" if source.has_transparency_data else "RGB")
            image.info.clear()
            out = BytesIO()
            if source.format == "PNG":
                image.save(out, "PNG")
                if out.tell() <= MAX_IMAGE:
                    return out.getvalue()
            out = BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=90)
            if out.tell() > MAX_IMAGE:
                raise ValueError("Image too large")
            return out.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid image") from exc


def encode_image(raw: bytes) -> str:
    return base64.b64encode(clean_image(raw)).decode("ascii")
