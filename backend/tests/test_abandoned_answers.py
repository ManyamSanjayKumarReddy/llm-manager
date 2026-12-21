"""An answer whose client has left must still give back its model slot and its connection.

On 2026-12-21 long requests outlived their callers' timeouts. When the model's answer came, the
caller was gone, Starlette never started the response body, and the connection to the model was
never closed: all 100 of the pool were taken, every health check timed out with PoolTimeout and
every model was marked down.
"""

import contextlib
import json
from typing import Any

import httpx
import pytest

from tests.conftest import Stack, StackFactory, eventually


async def _call_after_client_left(stack: Stack, token: str, spec_version: str) -> None:
    """Run one chat request through the app, the way uvicorn does when the client is gone."""
    body = json.dumps({"model": "a", "messages": []}).encode()
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", f"Bearer {token}".encode()),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 443),
    }
    sent_body = False

    async def receive() -> dict[str, Any]:
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}  # the caller timed out and left

    async def send(message: dict[str, Any]) -> None:
        if message["type"].startswith("http.response"):
            raise OSError("the client is gone")

    with contextlib.suppress(Exception):  # how the app reports a vanished client does not matter
        await stack.app(scope, receive, send)


@pytest.mark.parametrize("spec_version", ["2.4", "2.3"])
async def test_an_answer_nobody_reads_frees_its_connection_and_slot(
    make_stack: StackFactory, monkeypatch: pytest.MonkeyPatch, spec_version: str
) -> None:
    stack = await make_stack(reaper_interval_s=60)
    token = await stack.api_key()
    closed: list[int] = []
    original = httpx.Response.aclose

    async def counting_aclose(self: httpx.Response) -> None:
        if self.request.url.path.endswith("/chat/completions"):
            closed.append(self.status_code)
        await original(self)

    monkeypatch.setattr(httpx.Response, "aclose", counting_aclose)
    await _call_after_client_left(stack, token, spec_version)

    model = stack.container.manager.models["a"]

    async def freed() -> bool:
        return model.inflight == 0 and bool(closed)

    await eventually(freed)
    assert (await stack.chat(token, "a")).status_code == 200  # the model is still served
