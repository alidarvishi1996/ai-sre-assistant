"""Private SDK entry point. Exchange data only over the parent's pipes."""

import asyncio
import json
import os
import re
import sys
from pathlib import Path

from codex_cli_bin import bundled_codex_path  # type: ignore[import-untyped]
from openai_codex import (
    ApprovalMode,
    AsyncCodex,
    CodexConfig,
    ImageInput,
    Sandbox,
    TextInput,
    TurnResult,
)
from openai_codex.generated.v2_all import ListMcpServerStatusResponse

from services.shared.images import decode_image, encode_image

from ..core.models import AgentResult, ToolCall
from .isolation import restricted_command


def output_image(turn: TurnResult) -> str | None:
    """Only accept inline image bytes from completed SDK events, never paths or URLs."""
    for item in reversed(turn.items):
        event = item.root
        if event.type == "imageGeneration" and event.status == "completed" and not event.failure:
            data = getattr(event, "result", None)
            if data:
                return encode_image(decode_image(data))
        if (
            event.type == "mcpToolCall"
            and event.status.value == "completed"
            and event.error is None
            and event.result
        ):
            for content in event.result.content:
                if isinstance(content, dict) and content.get("type") == "image":
                    return encode_image(decode_image(content.get("data", "")))
    return None


def collect(turn: TurnResult) -> AgentResult:
    if turn.status.value != "completed" or not turn.final_response:
        raise RuntimeError("No completed answer")
    calls = []
    for item in turn.items:
        event = item.root
        if event.type == "mcpToolCall":
            ok = (
                event.status.value == "completed"
                and event.error is None
                and event.result is not None
                and bool(event.result.content or event.result.structured_content is not None)
            )
            calls.append(ToolCall(name=f"{event.server}.{event.tool}", success=ok))
        elif event.type in {"commandExecution", "fileChange", "webSearch", "dynamicToolCall"}:
            raise RuntimeError("Unexpected tool")
    usage = turn.usage.total if turn.usage else None
    return AgentResult(
        answer=turn.final_response,
        calls=calls,
        input_tokens=usage.input_tokens if usage else None,
        output_tokens=usage.output_tokens if usage else None,
    )


async def discover(
    client: AsyncCodex, thread_id: str, servers: dict[str, dict[str, list[str]]]
) -> dict[str, set[str]]:
    """Read the native thread inventory before sending any user content."""
    allowed: dict[str, set[str]] = {name: set() for name in servers}
    seen_cursors: set[str] = set()
    cursor = None
    while True:
        # The pinned SDK exposes this app-server method via its typed RPC client.
        page = await client._client.request(
            "mcpServerStatus/list",
            {"threadId": thread_id, "cursor": cursor},
            response_model=ListMcpServerStatusResponse,
        )
        for server in page.data:
            if server.name not in allowed or server.tools_error:
                continue
            rules = servers[server.name]
            for tool in server.tools.values():
                if "enabled_tools" in rules and tool.name not in rules["enabled_tools"]:
                    continue
                if tool.name in rules.get("disabled_tools", []):
                    continue
                hints = tool.annotations
                if (
                    isinstance(hints, dict)
                    and hints.get("readOnlyHint") is True
                    and hints.get("destructiveHint", False) is False
                    and re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", tool.name)
                ):
                    allowed[server.name].add(tool.name)
        cursor = page.next_cursor
        if not cursor:
            return allowed
        if cursor in seen_cursors:
            raise RuntimeError("Repeated MCP inventory cursor")
        seen_cursors.add(cursor)


def tool_flags(allowed: dict[str, set[str]]) -> list[str]:
    return [
        f"mcp_servers.{name}.enabled_tools={json.dumps(sorted(tools))}"
        if tools
        else f"mcp_servers.{name}.enabled=false"
        for name, tools in allowed.items()
    ]


async def run(
    cwd: str,
    overrides: list[str],
    servers: dict[str, dict[str, list[str]]],
    instructions: str,
    prompt: str,
    image_url: str | None = None,
    return_image: bool = False,
) -> AgentResult:
    home = Path(os.environ["CODEX_HOME"])
    scratch = Path(cwd) / "runtime"
    scratch.mkdir(mode=0o700)
    workspace = Path(cwd) / "workspace"
    workspace.mkdir(mode=0o700)
    args = restricted_command(bundled_codex_path(), home, Path(cwd))
    for filename in ("auth.json", "config.toml"):
        (Path(cwd) / filename).rename(scratch / filename)

    def config(flags: list[str]) -> CodexConfig:
        command = args.copy()
        for setting in flags:
            command.extend(["--config", setting])
        command.extend(["app-server", "--listen", "stdio://"])
        return CodexConfig(
            cwd=str(workspace),
            launch_args_override=tuple(command),
            env={"CODEX_HOME": str(scratch), "TMPDIR": str(workspace)},
        )

    async def start(client: AsyncCodex):
        return await client.thread_start(
            cwd=str(workspace),
            ephemeral=True,
            sandbox=Sandbox.read_only,
            approval_mode=ApprovalMode.deny_all,
            developer_instructions=instructions,
        )

    allowed: dict[str, set[str]] = {}
    if servers:
        async with AsyncCodex(config(overrides)) as probe:
            inventory = await start(probe)
            allowed = await discover(probe, inventory.id, servers)
    async with AsyncCodex(config(overrides + tool_flags(allowed))) as client:
        thread = await start(client)
        handle = await thread.turn(
            [TextInput(prompt), ImageInput(image_url)] if image_url else prompt
        )
        turn = await handle.run()
        output = None
        if return_image:
            try:
                output = output_image(turn)
            except ValueError:
                output = None
        if output and not turn.final_response:
            turn.final_response = "🖼️"
        result = collect(turn)
        result.image_base64 = output
        expected = {f"{name}.{tool}" for name, tools in allowed.items() for tool in tools}
        if any(call.name not in expected for call in result.calls):
            raise RuntimeError("Unexpected MCP tool")
        return result


if __name__ == "__main__":
    result = asyncio.run(run(**json.load(sys.stdin)))
    print(result.model_dump_json())
