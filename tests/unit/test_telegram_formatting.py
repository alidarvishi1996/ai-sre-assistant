from services.telegram_bot.formatting import format_answer, units


def spans(part):
    raw = part.text.encode("utf-16-le")
    return [
        (e.type, raw[2 * e.offset : 2 * (e.offset + e.length)].decode("utf-16-le"))
        for e in part.entities
    ]


def test_mixed_table():
    (part,) = format_answer("""## 🔎 ابزارهای موجود

| Service | وضعیت |
| --- | --- |
| 🦊 **Example** | فقط خواندنی |
| B | `read_data` |

- اجرای **مجاز**
- بررسی `logs`""")
    assert part.text.startswith("\u200f🔎")
    assert "Service: 🦊 Example\nوضعیت: فقط خواندنی" in part.text
    assert "• اجرای مجاز" in part.text
    assert all(mark not in part.text for mark in ("|", "**", "###", "`"))
    assert ("bold", "Example") in spans(part)
    assert ("code", "read_data") in spans(part)
    assert ("bold", "مجاز") in spans(part)


def test_literal_code_and_visible_links():
    (part,) = format_answer("<b>text</b> [label](https://example.org)\n\n```sh\necho '**x**'\n```")
    assert "<b>text</b> label (https://example.org)" in part.text
    assert spans(part) == [("pre", "echo '**x**'")]


def test_split_code():
    code = "😀" * 3000
    parts = list(format_answer("```\n" + code + "\n```"))
    assert len(parts) == 2
    assert "".join(p.text for p in parts) == code
    for part in parts:
        assert units(part.text) <= 4000
        assert spans(part) == [("pre", part.text)]


def test_numbered_lists_and_short_paragraphs():
    (part,) = format_answer("**Status**\n\n1. OK\n2. *Review*")
    assert part.text == "Status\n\n1. OK\n2. Review"
    assert spans(part) == [("bold", "Status"), ("italic", "Review")]
