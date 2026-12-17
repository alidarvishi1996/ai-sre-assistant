"""Private SDK entry point. Exchange data only over the parent's pipes."""

import asyncio
import json
import os
import sys
from pathlib import Path

from codex_cli_bin import bundled_codex_path  # type: ignore[import-untyped]
from openai_codex import (
    AsyncCodex,
    AsyncThread,
    CodexConfig,
    ImageInput,
    TextInput,
    TurnResult,
)
from openai_codex.generated.v2_all import (
    ListMcpServerStatusResponse,
    SandboxMode,
    ThreadStartParams,
)

from services.shared.images import decode_image, encode_image

from ..core.models import AgentResult, ToolCall
from .approval import ApprovalHandler, prompt_flags
from .inventory import DiscoveryError, Inventory, classify, report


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


async def discover(client: AsyncCodex, thread_id: str) -> Inventory:
    """Report the SDK inventory without using it as an authorization list."""
    inventory: Inventory = {}
    seen_cursors: set[str] = set()
    cursor = None
    while True:
        page = await client._client.request(
            "mcpServerStatus/list",
            {"threadId": thread_id, "cursor": cursor},
            response_model=ListMcpServerStatusResponse,
        )
        for server in page.data:
            if server.tools_error:
                inventory[server.name] = classify(server.tools_error)
                continue
            tools = inventory.setdefault(server.name, set())
            if isinstance(tools, set):
                tools.update(tool.name for tool in server.tools.values())
        cursor = page.next_cursor
        if not cursor:
            return inventory
        if cursor in seen_cursors:
            raise RuntimeError("Repeated MCP inventory cursor")
        seen_cursors.add(cursor)


# These flags apply to built-in host capabilities, independent of MCP.
HOST_FLAGS = (
    'web_search="disabled"',
    'history.persistence="none"',
    "project_doc_max_bytes=0",
    "features.shell_tool=false",
    "features.unified_exec=false",
    "features.hooks=false",
    "features.code_mode=false",
    "features.multi_agent=false",
    "features.multi_agent_v2=false",
)


async def run(
    cwd: str,
    instructions: str,
    prompt: str,
    image_url: str | None = None,
    return_image: bool = False,
    interactive: bool = False,
) -> AgentResult:
    workspace = Path(cwd) / "workspace"
    workspace.mkdir(mode=0o700)
    command = [str(bundled_codex_path())]
    flags = list(HOST_FLAGS)
    if interactive:
        flags.extend(prompt_flags(Path(os.environ["CODEX_HOME"])))
    for setting in flags:
        command.extend(["--config", setting])
    command.extend(["app-server", "--listen", "stdio://"])
    config = CodexConfig(cwd=str(workspace), launch_args_override=tuple(command))
    async with AsyncCodex(config) as client:
        if interactive:
            sync = client._client._sync
            sync._approval_handler = ApprovalHandler(sync._approval_handler)
        # The high-level helper always supplies an approval policy. Omit both
        # policy fields on the wire so native Codex configuration is authoritative.
        started = await client._client.thread_start(
            ThreadStartParams(
                cwd=str(workspace),
                ephemeral=True,
                sandbox=SandboxMode.read_only,
                developer_instructions=instructions,
            )
        )
        thread = AsyncThread(client, started.thread.id)
        payload = json.loads(prompt)
        inventory_only = payload["question"] == "/mcps" and not image_url
        try:
            inventory = await discover(client, thread.id)
        except Exception as exc:
            if inventory_only:
                raise
            payload["mcp_inventory"] = {}
            payload["mcp_discovery_error"] = classify(str(exc)).value
        else:
            if inventory_only:
                return AgentResult(answer=report(inventory, payload["language"]))
            payload["mcp_inventory"] = {
                name: {"error": tools.value} if isinstance(tools, DiscoveryError) else sorted(tools)
                for name, tools in inventory.items()
            }
        prompt = json.dumps(payload, ensure_ascii=False)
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
        return result


if __name__ == "__main__":
    result = asyncio.run(run(**json.loads(sys.stdin.readline())))
    print(result.model_dump_json())
