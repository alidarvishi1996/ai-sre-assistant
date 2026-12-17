"""Run each turn in a separate process group with an explicit environment."""

import asyncio
import json
import os
import re
import signal
import sys
import tempfile
import tomllib
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit

from ..config import Settings
from ..core.models import AgentRequest, AgentResult
from .isolation import validate_home

DISABLED = (
    "shell_tool",
    "unified_exec",
    "shell_snapshot",
    "apps",
    "plugins",
    "hooks",
    "code_mode",
    "multi_agent",
    "multi_agent_v2",
    "memories",
    "skill_mcp_dependency_install",
    "standalone_web_search",
)


def runtime_policy(settings: Settings) -> tuple[list[str], dict[str, dict[str, list[str]]]]:
    with (settings.codex_home / "config.toml").open("rb") as file:
        config = tomllib.load(file)
    servers = config.get("mcp_servers", {})
    if config.get("notify") or config.get("model_provider") or config.get("profile"):
        raise ValueError("Use a dedicated Codex home without custom execution settings")
    flags = [
        'approval_policy="never"',
        'sandbox_mode="read-only"',
        'web_search="disabled"',
        'history.persistence="none"',
        "project_doc_max_bytes=0",
        "features.skip_host_skill_discovery=true",
    ]
    flags.extend(f"features.{feature}=false" for feature in DISABLED)
    eligible = {}
    for name, server in servers.items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            raise ValueError("Unsupported MCP server name")
        url = urlsplit(server.get("url", ""))
        if (
            server.get("enabled", True)
            and url.scheme == "https"
            and url.hostname
            and url.username is None
            and not url.query
            and not url.fragment
            and not {"command", "env_http_headers", "bearer_token_env_var"}.intersection(server)
        ):
            restrictions = {}
            for key in ("enabled_tools", "disabled_tools"):
                if key in server:
                    names = server[key]
                    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                        raise ValueError("Invalid MCP tool restriction")
                    restrictions[key] = names
            eligible[name] = restrictions
        else:
            flags.append(f"mcp_servers.{name}.enabled=false")
    return flags, eligible


def worker_env(home: Path, cwd: str) -> dict[str, str]:
    env = {
        k: os.environ[k]
        for k in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR", "LANG")
        if k in os.environ
    }
    return dict(
        env,
        HOME=cwd,
        CODEX_HOME=str(home.resolve()),
        PATH="/usr/bin:/bin",
        PYTHONDONTWRITEBYTECODE="1",
    )


class CodexProvider:
    worker_module = "services.agent_gateway.providers.codex_worker"

    def __init__(self, settings: Settings):
        self.settings = settings
        validate_home(settings.codex_home)
        runtime_policy(settings)

    async def execute(self, request: AgentRequest) -> AgentResult:
        flags, servers = runtime_policy(self.settings)
        with tempfile.TemporaryDirectory(prefix="sre-") as cwd:
            payload = json.dumps(
                dict(**asdict(request), cwd=cwd, overrides=flags, servers=servers)
            ).encode()
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                self.worker_module,
                cwd=Path(__file__).resolve().parents[3],
                env=worker_env(self.settings.codex_home, cwd),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                output, _ = await proc.communicate(payload)
            finally:
                if proc.returncode is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    await proc.wait()
            if proc.returncode:
                raise RuntimeError("Codex worker failed")
            return AgentResult.model_validate_json(output)
