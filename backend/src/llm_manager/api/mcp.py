"""MCP served by Wakeful itself at ``/api/mcp``: an assistant needs only the address and a token.

The tools are those of the ``wakeful-mcp`` package. Here they read ``/api/read`` of this same
process, as the caller: the request's access token is checked at the door and then used for every
read, so this endpoint can never see more than the token can. Nothing is kept between requests.
"""

import asyncio
import contextlib
from collections.abc import AsyncIterator, Mapping
from contextvars import ContextVar
from typing import Any

import httpx
from fastapi import FastAPI
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send
from wakeful_mcp.client import Config, Wakeful
from wakeful_mcp.server import build_server

from llm_manager.services.leader import NOT_HERE, leadership

PATH = "/api/mcp"
_INTERNAL = "http://wakeful.internal"  # never looked up: the requests stay in this process
_BEARER = "bearer "

_token: ContextVar[str] = ContextVar("wakeful_mcp_token")


class _Self:
    """Reads this process's own ``/api/read`` with the token of the request being served."""

    def __init__(self, app: FastAPI) -> None:
        self._transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)

    async def get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
        api = Wakeful(Config(_INTERNAL, _token.get()), self._transport)
        try:
            return await api.get(path, params)
        finally:
            await api.aclose()


class McpEndpoint:
    """The ASGI app behind ``/api/mcp``: checks the access token, then speaks MCP."""

    def __init__(self, app: FastAPI) -> None:
        self._app = app
        server = build_server(_Self(app))
        # Only the session manager is used; the app this returns is not mounted. Its check of the
        # Host header is off: every request must carry a token, which no other web page can know.
        server.streamable_http_app(
            streamable_http_path=PATH,
            json_response=True,  # plain request and answer: nothing for a web server to buffer
            stateless_http=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )
        self._sessions = server.session_manager

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Must be entered for as long as requests are served (once per app).

        The SDK's session manager has to be left by the task that entered it, so it lives in a task
        of its own rather than in whichever task starts and stops the app.
        """
        ready, stop = asyncio.Event(), asyncio.Event()

        async def serve() -> None:
            async with self._sessions.run():
                ready.set()
                await stop.wait()

        task = asyncio.create_task(serve(), name="mcp")
        waiting = asyncio.ensure_future(ready.wait())
        await asyncio.wait({task, waiting}, return_when=asyncio.FIRST_COMPLETED)
        waiting.cancel()
        if task.done():
            task.result()  # it could not start: say why
        try:
            yield
        finally:
            stop.set()
            await task

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """One MCP request."""
        refusal, token = await self._admit(Request(scope))
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        reset = _token.set(token)
        try:
            await self._sessions.handle_request(scope, receive, send)
        finally:
            _token.reset(reset)

    async def _admit(self, request: Request) -> tuple[JSONResponse | None, str]:
        if not leadership.active:
            return JSONResponse({"detail": NOT_HERE}, 503, headers={"Retry-After": "10"}), ""
        header = request.headers.get("authorization", "")
        token = header[len(_BEARER) :].strip() if header.lower().startswith(_BEARER) else ""
        if await self._app.state.container.access_tokens.authenticate(token) is None:
            return JSONResponse({"detail": "invalid access token"}, 401), ""
        return None, token


def mount_mcp(app: FastAPI) -> McpEndpoint:
    """Serve MCP at ``/api/mcp``. The caller runs the returned endpoint in the app's lifespan."""
    endpoint = McpEndpoint(app)
    app.router.routes.append(Route(PATH, endpoint=endpoint))
    return endpoint
