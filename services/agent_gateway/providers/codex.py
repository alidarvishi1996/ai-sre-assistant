"""Run each turn in a separate process group with an explicit environment."""

import asyncio
import json
import os
import signal
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

from ..config import Settings
from ..core.approvals import current
from ..core.models import AgentRequest, AgentResult


def worker_env(home: Path) -> dict[str, str]:
    """Preserve the operator's MCP environment without exporting application keys."""
    env = os.environ.copy()
    for key in ("AGENT_GATEWAY_API_KEY", "TELEGRAM_BOT_TOKEN"):
        env.pop(key, None)
    env.update(CODEX_HOME=str(home.resolve()), PYTHONDONTWRITEBYTECODE="1")
    return env


class CodexProvider:
    worker_module = "services.agent_gateway.providers.codex_worker"

    def __init__(self, settings: Settings):
        self.settings = settings

    async def execute(self, request: AgentRequest) -> AgentResult:
        with tempfile.TemporaryDirectory(prefix="sre-") as cwd:
            flow = current.get()
            data = dict(**asdict(request), cwd=cwd)
            if flow:
                data["interactive"] = True
            payload = json.dumps(data).encode()
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                self.worker_module,
                cwd=Path(__file__).resolve().parents[3],
                env=worker_env(self.settings.codex_home),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            try:
                if flow is None:
                    output, _ = await proc.communicate(payload)
                else:
                    assert proc.stdin and proc.stdout
                    proc.stdin.write(payload + b"\n")
                    await proc.stdin.drain()
                    while (first := await proc.stdout.read(1)) == b"?":
                        challenge = json.loads(await proc.stdout.readline())
                        accepted = await flow.confirm(**challenge)
                        proc.stdin.write(b"yes\n" if accepted else b"no\n")
                        await proc.stdin.drain()
                    output = first + await proc.stdout.read()
                    await proc.wait()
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
