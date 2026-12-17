"""Exercise the live-test oracle using synthetic SDK-shaped pages."""

import json
from types import SimpleNamespace as Record

import pytest

from tests.live.verify import verify


def page(path, cursor=None, after=None):
    info = {"hasNextPage": cursor is not None, "endCursor": cursor}
    payload = {"projects": {"nodes": [{"fullPath": path}], "pageInfo": info}}
    return Record(
        root=Record(
            type="mcpToolCall",
            tool="list_projects",
            server="gitlab",
            arguments={"after": after},
            error=None,
            status=Record(value="completed"),
            result=Record(
                structured_content=None, content=[{"type": "text", "text": json.dumps(payload)}]
            ),
        )
    )


def turn(items, answer):
    return Record(items=items, final_response=answer, status=Record(value="completed"), usage=None)


def test_all_pages():
    first = page("sample/a", "next")
    second = page("sample/b", after="next")
    result = verify(turn([first, second], "sample/a sample/b"))
    assert len(result.calls) == 2


@pytest.mark.parametrize(
    "items",
    [
        [],
        [page("sample/a", "next")],
        [page("sample/b")],
        [page("sample/a", "next"), page("sample/a", after="incorrect")],
    ],
)
def test_reject_unsupported_answer(items):
    with pytest.raises(ValueError):
        verify(turn(items, "sample/a"))
