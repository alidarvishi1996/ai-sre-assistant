"""Create private local settings from the public templates, without overwriting files."""

import os
import secrets
from pathlib import Path


def initialize(root: Path) -> None:
    for name in (".env", ".env.telegram"):
        destination = root / name
        template = (root / f"{name}.example").read_text(encoding="utf-8")
        if name == ".env":
            placeholder = "AGENT_GATEWAY_API_KEY=\n"
            if template.count(placeholder) != 1:
                raise ValueError("Expected one blank gateway key in .env.example")
            template = template.replace(
                placeholder, f"AGENT_GATEWAY_API_KEY={secrets.token_urlsafe(32)}\n"
            )
        try:
            fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            print(f"Kept existing {name}")
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(template)
        print(f"Created {name}")


if __name__ == "__main__":
    initialize(Path(__file__).resolve().parents[1])
