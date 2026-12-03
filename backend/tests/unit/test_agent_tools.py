from __future__ import annotations

import httpx
import pytest
import respx

from app.ai.tools import TOOL_NAMES, TOOL_SCHEMAS
from app.integrations.gmail.client import GmailClient, GmailError
from app.services.actions import args_hash


def test_tool_schemas_are_strict_and_never_take_a_user_id():
    for tool in TOOL_SCHEMAS:
        schema = tool["input_schema"]
        assert tool["strict"] is True
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
        assert "user_id" not in schema["properties"]
    # nothing that sends, deletes or modifies mail exists as a tool
    assert not {n for n in TOOL_NAMES if any(w in n for w in ("send", "delete", "trash", "modify"))}


def test_args_hash_is_canonical():
    assert args_hash({"a": 1, "b": [1, 2]}) == args_hash({"b": [1, 2], "a": 1})
    assert args_hash({"a": 1}) != args_hash({"a": 2})


async def _token(_: str | None) -> str:
    return "ya29.t"


@respx.mock
async def test_draft_creation_is_not_retried_after_a_server_error():
    route = respx.post("https://gmail.googleapis.com/gmail/v1/users/me/drafts").mock(
        return_value=httpx.Response(503)
    )

    async def no_sleep(_: float) -> None:
        return None

    async with httpx.AsyncClient() as http:
        client = GmailClient(http, _token, sleep=no_sleep)
        with pytest.raises(GmailError):
            await client.create_draft(b"To: a@example.com\r\n\r\nhi", None)
    assert route.call_count == 1  # the draft may exist: never create it twice
