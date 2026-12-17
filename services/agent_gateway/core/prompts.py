import json
import re
from pathlib import Path

from .models import AgentRequest, AskRequest

ROOT = Path(__file__).resolve().parents[1] / "prompts"
INSTRUCTIONS = "\n".join(
    (ROOT / name).read_text(encoding="utf-8") for name in ("system.md", "general.md")
)


def build_prompt(
    req: AskRequest, history: list[tuple[str, str]], default: str, image_url: str | None = None
) -> AgentRequest:
    language = req.language or (
        default
        if req.message == "/mcps"
        else (
            "fa"
            if re.search(r"[\u0600-\u06ff]", req.message)
            else "en"
            if re.search("[a-zA-Z]", req.message)
            else default
        )
    )
    return AgentRequest(
        INSTRUCTIONS,
        json.dumps(
            {
                "language": language,
                "history": history,
                "question": req.message,
                "return_image": req.return_image,
            },
            ensure_ascii=False,
        ),
        image_url,
        req.return_image,
    )
