"""Render a safe Markdown subset as plain text with Telegram entity offsets."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from aiogram.types import MessageEntity
from markdown_it import MarkdownIt
from markdown_it.token import Token

from .messages import chunks

MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
STYLES = {"strong": "bold", "em": "italic", "s": "strikethrough"}
RTL = re.compile(r"[\u0600-\u06ff]")
Run = tuple[str, str | None]


def inline(token: Token, heading: bool = False) -> list[Run]:
    runs: list[Run] = []
    styles = []
    href = ""
    for part in token.children or []:
        kind = part.type.split("_")[0]
        if kind in STYLES:
            if part.nesting == 1:
                styles.append(STYLES[kind])
            elif styles:
                styles.pop()
        elif part.type == "code_inline":
            runs.append((part.content, "code"))
        elif part.type in {"softbreak", "hardbreak"}:
            runs.append(("\n", None))
        elif part.type == "link_open":
            # Keep destinations visible instead of trusting model-generated hidden links.
            href = str(part.attrGet("href") or "")
        elif part.type == "link_close":
            if href.startswith(("https://", "http://")) and (not runs or runs[-1][0] != href):
                runs.append((f" ({href})", None))
        elif part.content:
            runs.append((part.content, "bold" if heading else styles[-1] if styles else None))
    return runs


def blocks(text: str) -> Iterator[tuple[str, list[Run]]]:
    """Emit the separator and styled runs for each paragraph or table row."""
    lists: list[int | None] = []
    prefix = ""
    first_item = False
    heading = False
    table = False
    headers: list[str] = []
    cells: list[list[Run]] = []
    for token in MARKDOWN.parse(text):
        match token.type:
            case "heading_open":
                heading = True
            case "heading_close":
                heading = False
            case "bullet_list_open":
                first_item = not lists
                lists.append(None)
            case "ordered_list_open":
                first_item = not lists
                lists.append(int(token.attrGet("start") or 1))
            case "bullet_list_close" | "ordered_list_close":
                lists.pop()
            case "list_item_open":
                number = lists[-1]
                prefix = "  " * (len(lists) - 1) + ("• " if number is None else f"{number}. ")
                if number is not None:
                    lists[-1] = number + 1
            case "list_item_close":
                prefix = ""
            case "table_open":
                table = True
                headers = []
            case "table_close":
                table = False
            case "tr_open":
                cells = []
            case "tr_close":
                if not headers:
                    headers = ["".join(s for s, _ in cell) for cell in cells]
                else:
                    row: list[Run] = []
                    for label, cell in zip(headers, cells, strict=True):
                        if row:
                            row.append(("\n", None))
                        if label:
                            row.extend([(label, "bold"), (": ", None)])
                        row.extend(cell or [("—", None)])
                    yield "\n\n", row
            case "inline" if table:
                cells.append(inline(token))
            case "inline":
                runs = inline(token, heading)
                if prefix:
                    runs.insert(0, (prefix, None))
                    prefix = ""
                yield "\n" if lists and not first_item else "\n\n", runs
                first_item = False
            case "fence" | "code_block":
                yield "\n\n", [(token.content.rstrip("\n"), "pre")]


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


@dataclass
class Part:
    text: str = ""
    entities: list[MessageEntity] = field(default_factory=list)
    size: int = 0

    def append(self, text: str, style: str | None) -> None:
        length = units(text)
        if style and text.strip() and len(self.entities) < 95:
            self.entities.append(MessageEntity(type=style, offset=self.size, length=length))
        self.size += length
        self.text += text


def format_answer(text: str) -> Iterator[Part]:
    """Keep blocks together when possible. Split oversized runs without cutting emoji."""
    part = Part()
    remaining = 100000
    for gap, runs in blocks(text):
        raw = "".join(value for value, _ in runs)
        if not raw.strip():
            continue
        if RTL.search(raw) and runs[0][1] != "pre" and units(raw) < 4000:
            runs.insert(0, ("\u200f", None))
        size = sum(units(value) for value, _ in runs)
        # Bound expansion when a long table header repeats on many rows.
        remaining -= len(raw)
        if remaining < 0:
            if part.text.strip():
                yield part
            yield Part(text="… [truncated]", size=13)
            return
        if part.text and part.size + units(gap) + size > 4000:
            yield part
            part = Part()
        if part.text:
            part.append(gap, None)
        for value, style in runs:
            for piece in chunks(value):
                if part.size + units(piece) > 4000:
                    if part.text.strip():
                        yield part
                    part = Part()
                part.append(piece, style)
    if part.text.strip():
        yield part
    elif not part.text:
        for piece in chunks(text):
            yield Part(text=piece, size=units(piece))
