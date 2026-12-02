"""The tools, driven through a real MCP client against a pretend Wakeful."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from mcp import Client

from wakeful_mcp.client import Config, ConfigError, Wakeful, config_from_env
from wakeful_mcp.server import build_server

TOKEN = "wka_" + "x" * 43
Handler = Callable[[httpx.Request], httpx.Response]


class Pretend:
    """Answers like ``/api/read`` and remembers what was asked."""

    def __init__(self, handler: Handler | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.handler = handler

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.handler:
            return self.handler(request)
        if request.url.path.endswith(("/servers", "/requirements")):
            return httpx.Response(200, json=[{"name": "edge"}])
        return httpx.Response(200, json={"ok": True, "path": request.url.path})


@asynccontextmanager
async def connected(pretend: Pretend) -> AsyncIterator[Client]:
    api = Wakeful(Config("https://wakeful.test", TOKEN), httpx.MockTransport(pretend))
    async with Client(build_server(api)) as client:
        yield client


async def call(client: Client, name: str, **arguments: Any) -> tuple[bool, str, Any]:
    result = await client.call_tool(name, arguments)
    text = " ".join(getattr(c, "text", "") for c in result.content)
    return bool(result.is_error), text, result.structured_content


TOOLS: dict[str, tuple[dict[str, Any], str]] = {
    "get_status": ({}, "/api/read/status"),
    "list_models": ({}, "/api/read/models"),
    "list_servers": ({}, "/api/read/servers"),
    "check_server": ({"server_name": "edge"}, "/api/read/servers/edge/check"),
    "get_server_load": ({"server_name": "edge"}, "/api/read/servers/edge/load"),
    "get_usage": ({"days": 3}, "/api/read/usage"),
    "get_model_stats": ({}, "/api/read/stats"),
    "list_events": ({"model": "a", "limit": 5}, "/api/read/events"),
    "list_requirements": ({}, "/api/read/requirements"),
}


async def test_every_tool_is_marked_read_only() -> None:
    async with connected(Pretend()) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == set(TOOLS)
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


@pytest.mark.parametrize("name", sorted(TOOLS))
async def test_each_tool_reads_its_route_with_the_token(name: str) -> None:
    arguments, path = TOOLS[name]
    pretend = Pretend()
    async with connected(pretend) as client:
        failed, text, structured = await call(client, name, **arguments)
    assert not failed, text
    assert structured
    [request] = pretend.requests
    assert request.method == "GET"
    assert request.url.path == path
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


async def test_arguments_become_query_parameters() -> None:
    pretend = Pretend()
    async with connected(pretend) as client:
        await call(client, "list_events", model="qwen", limit=5)
        await call(client, "get_usage", days=30)
    assert dict(pretend.requests[0].url.params) == {"page_size": "5", "model": "qwen"}
    assert dict(pretend.requests[1].url.params) == {"days": "30"}


@pytest.mark.parametrize("bad", ["../users", "a/b", "edge?x=1", "", "EDGE"])
async def test_a_server_name_cannot_reach_another_route(bad: str) -> None:
    pretend = Pretend()
    async with connected(pretend) as client:
        failed, text, _ = await call(client, "check_server", server_name=bad)
    assert failed
    assert "server name" in text
    assert pretend.requests == []


async def test_a_value_out_of_range_is_refused_before_asking() -> None:
    pretend = Pretend()
    async with connected(pretend) as client:
        failed, _, _ = await call(client, "get_usage", days=0)
    assert failed
    assert pretend.requests == []


@pytest.mark.parametrize(
    ("status", "body", "said"),
    [
        (401, {"detail": "invalid access token"}, "refused the token"),
        (404, {"detail": "server 'edge' is not registered"}, "not registered"),
        (503, {"detail": "the agent on edge is not connected"}, "not connected"),
    ],
)
async def test_a_refusal_is_explained(status: int, body: dict[str, str], said: str) -> None:
    pretend = Pretend(lambda _: httpx.Response(status, json=body))
    async with connected(pretend) as client:
        failed, text, _ = await call(client, "check_server", server_name="edge")
    assert failed
    assert said in text
    assert TOKEN not in text


async def test_an_unreachable_wakeful_is_explained() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with connected(Pretend(down)) as client:
        failed, text, _ = await call(client, "get_status")
    assert failed
    assert "cannot reach Wakeful" in text


async def test_a_redirect_is_not_followed() -> None:
    pretend = Pretend(lambda _: httpx.Response(302, headers={"location": "https://evil.test/"}))
    async with connected(pretend) as client:
        failed, _, _ = await call(client, "get_status")
    assert failed
    assert len(pretend.requests) == 1


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"WAKEFUL_URL": "https://w.test"},
        {"WAKEFUL_URL": "http://w.test", "WAKEFUL_TOKEN": TOKEN},
        {"WAKEFUL_URL": "ftp://w.test", "WAKEFUL_TOKEN": TOKEN},
        {"WAKEFUL_URL": "https://w.test", "WAKEFUL_TOKEN": "lm_an_api_key"},
    ],
)
def test_unsafe_or_missing_settings_are_refused(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        config_from_env(env)


def test_good_settings() -> None:
    config = config_from_env({"WAKEFUL_URL": "http://127.0.0.1:8000/", "WAKEFUL_TOKEN": TOKEN})
    assert config == Config("http://127.0.0.1:8000", TOKEN)
