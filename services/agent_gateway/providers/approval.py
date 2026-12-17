"""Translate Codex MCP approval events into bounded, non-secret target summaries."""

import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

TOOLS = ("resources_create_or_update", "resources_delete", "pods_delete", "pods_run")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,252}")


def prompt_flags(home: Path) -> list[str]:
    path = home / "config.toml"
    if not path.exists():
        return []
    with path.open("rb") as stream:
        servers = tomllib.load(stream).get("mcp_servers", {})
    if "kubernetes" not in servers:
        return []
    return [f'mcp_servers.kubernetes.tools.{tool}.approval_mode="prompt"' for tool in TOOLS]


def targets(tool: str, params: dict) -> list[str]:
    if tool == "resources_create_or_update":
        raw = params["resource"]
        if not isinstance(raw, str) or len(raw) > 131072:
            raise ValueError
        documents = yaml.safe_load_all(raw)
    else:
        documents = iter(
            [
                {
                    "kind": "Pod" if tool.startswith("pods_") else params.get("kind"),
                    "metadata": params,
                }
            ]
        )
    result: list[str] = []
    for doc in documents:
        if not isinstance(doc, dict) or len(result) >= 5:
            raise ValueError
        meta = doc["metadata"]
        kind = doc["kind"]
        name = meta["name"]
        namespace = meta.get("namespace")
        if kind == "List" or not NAME.fullmatch(kind) or not NAME.fullmatch(name):
            raise ValueError
        if namespace is not None and not NAME.fullmatch(namespace):
            raise ValueError
        result.append(f"{kind}  ·  {namespace + '/' if namespace else ''}{name}")
    if not result:
        raise ValueError
    return result


def exchange(tool: str, summary: list[str]) -> bool:
    # The SDK calls this on its reader thread while the original call is suspended.
    print("?" + json.dumps({"tool": tool, "targets": summary}), flush=True)
    return sys.stdin.readline() == "yes\n"


class ApprovalHandler:
    def __init__(self, fallback):
        self.fallback = fallback
        self.cancelled = False

    def __call__(self, method: str, params: dict | None) -> dict[str, Any]:
        data = params or {}
        meta = data.get("_meta") or {}
        if (
            method != "mcpServer/elicitation/request"
            or data.get("serverName") != "kubernetes"
            or not isinstance(meta, dict)
            or meta.get("codex_approval_kind") != "mcp_tool_call"
            or meta.get("tool_name") not in TOOLS
        ):
            return self.fallback(method, params)
        tool = meta["tool_name"]
        try:
            approve = (
                not self.cancelled
                and data.get("mode") == "form"
                and not data.get("requestedSchema", {}).get("properties")
                and exchange(tool, targets(tool, meta["tool_params"]))
            )
        except (
            TypeError,
            KeyError,
            ValueError,
            AttributeError,
            RecursionError,
            yaml.YAMLError,
            OSError,
        ):
            approve = False
        if not approve:
            self.cancelled = True
        return {"action": "accept" if approve else "decline", "content": {} if approve else None}
