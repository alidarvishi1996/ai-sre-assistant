import re

PATTERNS = [
    r"\b[0-9]{6,15}:[A-Za-z0-9_-]{30,}",
    r"-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-]*PRIVATE KEY-----|$)",
    r"(?i)\b(?:bearer|basic)\s+[^\s,;]+",
    r"""(?i)\b(?:[\w-]*(?:token|password|passwd|secret|api[_-]?key|access[_-]?key|authorization))\b["']?\s*[:=]\s*(?:"[^"]*"|'[^']*'|[^\s,;]+)""",
    r"\b(?:glpat-|sk-|gh[pousr]_|github_pat_|AKIA)[a-zA-Z0-9_=-]{8,}",
    r"\b[\w+.-]+://[^\s/@]+:[^\s/@]+@",
]


def redact(value: str) -> str:
    for pattern in PATTERNS:
        value = re.sub(pattern, "[REDACTED]", value)
    return value
