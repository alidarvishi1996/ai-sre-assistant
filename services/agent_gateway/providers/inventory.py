"""Format SDK discovery results without exposing connection details or errors."""

import re
from enum import StrEnum


class DiscoveryError(StrEnum):
    RATE_LIMITED = "rate_limited"
    AUTH = "authentication_failed"
    FORBIDDEN = "access_denied"
    TIMEOUT = "timeout"
    UNKNOWN = "discovery_failed"


def classify(error: str) -> DiscoveryError:
    """Only emit stable categories. SDK error text can contain private values."""
    text = error.casefold()
    if re.search(r"\b429\b|too many requests|rate[ _-]?limit", text):
        return DiscoveryError.RATE_LIMITED
    if re.search(r"\b401\b|unauthorized|invalid_grant|authentication required|auth required", text):
        return DiscoveryError.AUTH
    if re.search(r"\b403\b|forbidden", text):
        return DiscoveryError.FORBIDDEN
    if "timed out" in text or "timeout" in text:
        return DiscoveryError.TIMEOUT
    return DiscoveryError.UNKNOWN


MESSAGES = {
    DiscoveryError.RATE_LIMITED: (
        "Rate limited. Wait before retrying.",
        "تعداد درخواست‌ها از حد مجاز گذشته. کمی صبر کن و بعد دوباره امتحان کن.",
    ),
    DiscoveryError.AUTH: (
        "Check your login in Codex.",
        "احراز هویت ناموفق بود. ورود به سرویس رو در Codex بررسی کن.",
    ),
    DiscoveryError.FORBIDDEN: ("Access denied during discovery.", "دسترسی به فهرست ابزارها رد شد."),
    DiscoveryError.TIMEOUT: ("Discovery timed out.", "زمان دریافت فهرست ابزارها تمام شد."),
    DiscoveryError.UNKNOWN: ("Discovery failed.", "دریافت فهرست ابزارها ناموفق بود."),
}

type Inventory = dict[str, set[str] | DiscoveryError]


def report(inventory: Inventory, language: str) -> str:
    fa = int(language == "fa")
    rows = [("**MCP inventory**", "**فهرست سرورهای MCP**")[fa]]
    for name, tools in sorted(inventory.items()):
        rows.append(f"`{name}`")
        if isinstance(tools, DiscoveryError):
            rows.append(MESSAGES[tools][fa])
        elif not tools:
            rows.append(("No tools reported.", "ابزاری گزارش نشد.")[fa])
        else:
            rows.extend(f"- `{tool}`" for tool in sorted(tools))
    if not inventory:
        rows.append(("No servers reported.", "سروری گزارش نشد.")[fa])
    rows.append(
        (
            "Discovery only. No MCP tool was called.",
            "فقط فهرست ابزارها بررسی شد. هیچ ابزار MCP اجرا نشد.",
        )[fa]
    )
    return "\n".join(rows)
