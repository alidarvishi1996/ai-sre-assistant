"""Instrument the actual SDK result in the private worker, before serialization."""

import asyncio
import json
import sys

from services.agent_gateway.providers import codex_worker as worker

original = worker.collect


def find_page(value):
    if isinstance(value, dict):
        if "nodes" in value and "pageInfo" in value:
            return value
        for child in value.values():
            if page := find_page(child):
                return page
    return None


def verify(turn):
    result = original(turn)
    expected_cursor = None
    paths = set()
    pages = 0
    for item in turn.items:
        event = item.root
        if event.type != "mcpToolCall" or event.tool != "list_projects":
            continue
        args = event.arguments
        if args.get("group_id") or args.get("search") or args.get("after") != expected_cursor:
            raise ValueError("Unexpected scope or page")
        if pages and not expected_cursor:
            raise ValueError("Unexpected repeated first page")
        page = find_page(event.result.structured_content)
        if not page:
            for content in event.result.content:
                if content.get("type") == "text":
                    page = find_page(json.loads(content["text"]))
                    if page:
                        break
        if not page:
            raise ValueError("Missing page evidence")
        paths.update(node["fullPath"] for node in page["nodes"])
        info = page["pageInfo"]
        expected_cursor = info["endCursor"] if info["hasNextPage"] else None
        if info["hasNextPage"] and not expected_cursor:
            raise ValueError("Missing continuation cursor")
        pages += 1
    if (
        not pages
        or not paths
        or expected_cursor
        or not all(path in result.answer for path in paths)
    ):
        raise ValueError("Incomplete project coverage")
    return result


if __name__ == "__main__":
    worker.collect = verify
    print(asyncio.run(worker.run(**json.load(sys.stdin))).model_dump_json())
