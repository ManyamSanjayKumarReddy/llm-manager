"""``/api/mcp``: Wakeful as an MCP server, driven by the real MCP client."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from tests.conftest import HTTPS, Stack, StackFactory
from tests.test_containers import admin, with_agent

URL = f"{HTTPS}/api/mcp"
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
ACCEPT = {"Accept": "application/json, text/event-stream"}


async def make_token(stack: Stack) -> str:
    _, token = await stack.container.access_tokens.create("assistant", created_by=None, actor="t")
    return token


@asynccontextmanager
async def assistant(stack: Stack, token: str) -> AsyncIterator[Client]:
    """The official MCP client, talking to the app over HTTP with only the token."""
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=stack.app),
            headers={"Authorization": f"Bearer {token}"},
        ) as http,
        Client(streamable_http_client(URL, http_client=http)) as client,
    ):
        yield client


async def call(client: Client, name: str, **arguments: Any) -> tuple[bool, str, Any]:
    result = await client.call_tool(name, arguments)
    text = " ".join(getattr(c, "text", "") for c in result.content)
    return bool(result.is_error), text, result.structured_content


async def post(stack: Stack, headers: dict[str, str]) -> httpx.Response:
    return await stack.anonymous().post("/api/mcp", json=LIST_TOOLS, headers={**ACCEPT, **headers})


async def test_an_assistant_reads_wakeful_with_only_the_address_and_a_token(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    async with assistant(stack, await make_token(stack)) as client:
        tools = (await client.list_tools()).tools
        assert len(tools) == 9
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)
        failed, text, data = await call(client, "list_models")
        assert not failed, text
        assert {m["name"] for m in data["items"]} == {"a", "b", "c"}
        failed, text, data = await call(client, "get_status")
        assert not failed, text
        assert set(data["models"]) == {"a", "b", "c"}


async def test_checking_a_server_over_mcp_records_nothing(make_stack: StackFactory) -> None:
    stack = await make_stack()
    session = await admin(stack)
    await with_agent(stack, session)
    async with assistant(stack, await make_token(stack)) as client:
        failed, text, data = await call(client, "check_server", server_name="this-server")
        assert not failed, text
        assert data["ok"] is True
        failed, text, _ = await call(client, "check_server", server_name="nowhere")
        assert failed
        assert "not registered" in text
    assert "server.verify" not in (await session.get("/api/audit")).text


@pytest.mark.parametrize("who", ["nobody", "api key", "wrong token", "session"])
async def test_only_an_access_token_opens_the_door(make_stack: StackFactory, who: str) -> None:
    stack = await make_stack()
    if who == "session":
        client = await admin(stack)
        csrf = {"x-csrf-token": str(client.headers.get("x-csrf-token", ""))}
        response = await client.post("/api/mcp", json=LIST_TOOLS, headers={**ACCEPT, **csrf})
    else:
        value = {"nobody": "", "api key": await stack.api_key(), "wrong token": "wka_wrong"}[who]
        response = await post(stack, {"Authorization": f"Bearer {value}"} if value else {})
    assert response.status_code == 401, response.text


async def test_a_revoked_token_is_turned_away_at_once(make_stack: StackFactory) -> None:
    stack = await make_stack()
    row, token = await stack.container.access_tokens.create("x", created_by=None, actor="t")
    headers = {"Authorization": f"Bearer {token}"}
    assert (await post(stack, headers)).status_code == 200
    await stack.container.access_tokens.revoke(row.id, actor="t", ip=None)
    assert (await post(stack, headers)).status_code == 401


async def test_another_web_site_cannot_post_to_it_from_a_browser(make_stack: StackFactory) -> None:
    stack = await make_stack()
    headers = {
        "Authorization": f"Bearer {await make_token(stack)}",
        "Origin": "https://evil.example",
        "Sec-Fetch-Site": "cross-site",
    }
    assert (await post(stack, headers)).status_code == 403


async def test_two_callers_each_read_with_their_own_token(make_stack: StackFactory) -> None:
    stack = await make_stack()
    row, first = await stack.container.access_tokens.create("one", created_by=None, actor="t")
    second = await make_token(stack)
    async with assistant(stack, first) as a, assistant(stack, second) as b:
        await stack.container.access_tokens.revoke(row.id, actor="t", ip=None)
        failed, _, _ = await call(b, "list_models")
        assert not failed  # the other caller's token still works
        with pytest.raises(Exception):  # noqa: B017, PT011 - the client reports the refusal
            await a.call_tool("list_models", {})
