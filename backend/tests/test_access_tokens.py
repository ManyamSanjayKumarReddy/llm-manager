"""Access tokens read ``/api/read`` and nothing else."""

import httpx
import pytest

from llm_manager.db.models import Role, User
from tests.conftest import Stack, StackFactory
from tests.test_containers import admin, with_agent

READ_PATHS = [
    "/api/read/status",
    "/api/read/models",
    "/api/read/servers",
    "/api/read/usage",
    "/api/read/stats",
    "/api/read/events",
    "/api/read/requirements",
]


def bearer(stack: Stack, token: str) -> httpx.AsyncClient:
    client = stack.anonymous()
    client.headers["Authorization"] = f"Bearer {token}"
    return client


async def make_token(stack: Stack, label: str = "assistant") -> tuple[str, str]:
    """A token made by a signed-in admin: (its id, the token)."""
    client = await admin(stack)
    created = await client.post("/api/access-tokens", json={"label": label})
    assert created.status_code == 201, created.text
    return created.json()["id"], created.json()["token"]


async def test_a_token_reads_every_read_only_route(make_stack: StackFactory) -> None:
    stack = await make_stack()
    _, token = await make_token(stack)
    reader = bearer(stack, token)
    for path in READ_PATHS:
        response = await reader.get(path)
        assert response.status_code == 200, (path, response.text)
    models = (await reader.get("/api/read/models")).json()["items"]
    assert {m["name"] for m in models} == {"a", "b", "c"}


async def test_the_token_is_shown_once_and_listed_without_it(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    created = (await client.post("/api/access-tokens", json={"label": "assistant"})).json()
    assert created["token"].startswith("wka_")
    listed = (await client.get("/api/access-tokens")).json()
    assert listed[0]["label"] == "assistant"
    assert listed[0]["prefix"] == created["token"][:10]
    assert "token" not in listed[0]
    assert created["token"] not in (await client.get("/api/audit")).text


@pytest.mark.parametrize(
    "path",
    [
        "/api/users",
        "/api/keys",
        "/api/audit",
        "/api/access-tokens",
        "/api/models",
        "/api/servers",
        "/api/status",
        "/v1/models",
    ],
)
async def test_a_token_reaches_nothing_else(make_stack: StackFactory, path: str) -> None:
    stack = await make_stack()
    _, token = await make_token(stack)
    assert (await bearer(stack, token).get(path)).status_code == 401


async def test_a_token_cannot_change_anything_or_call_a_model(make_stack: StackFactory) -> None:
    stack = await make_stack()
    _, token = await make_token(stack)
    reader = bearer(stack, token)
    assert (await reader.post("/api/keys", json={"label": "x"})).status_code in {401, 403}
    assert (await reader.post("/api/models/a/sleep")).status_code in {401, 403}
    chat = await reader.post("/v1/chat/completions", json={"model": "a", "messages": []})
    assert chat.status_code == 401
    assert (await reader.post("/api/read/status")).status_code == 405


async def test_api_keys_and_sessions_do_not_open_the_read_routes(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    session = await admin(stack)
    key = await stack.api_key()
    for client in (stack.anonymous(), bearer(stack, key), bearer(stack, "wka_wrong"), session):
        assert (await client.get("/api/read/status")).status_code == 401


async def test_a_revoked_token_stops_working(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    created = (await client.post("/api/access-tokens", json={"label": "x"})).json()
    reader = bearer(stack, created["token"])
    assert (await reader.get("/api/read/status")).status_code == 200
    assert (await client.delete(f"/api/access-tokens/{created['id']}")).status_code == 204
    assert (await reader.get("/api/read/status")).status_code == 401
    assert (await client.delete(f"/api/access-tokens/{created['id']}")).status_code == 404


@pytest.mark.parametrize("change", [{"is_active": False}, {"role": Role.VIEWER}])
async def test_a_token_dies_with_its_makers_admin_rights(
    make_stack: StackFactory, change: dict[str, object]
) -> None:
    stack = await make_stack()
    _, token = await make_token(stack)
    reader = bearer(stack, token)
    assert (await reader.get("/api/read/status")).status_code == 200
    await User.all().update(**change)
    assert (await reader.get("/api/read/status")).status_code == 401


async def test_removing_the_maker_removes_the_token(make_stack: StackFactory) -> None:
    stack = await make_stack()
    _, token = await make_token(stack)
    await User.all().delete()
    assert (await bearer(stack, token).get("/api/read/status")).status_code == 401


async def test_a_command_line_token_has_no_maker_and_works(make_stack: StackFactory) -> None:
    stack = await make_stack()
    _, token = await stack.container.access_tokens.create("cli", created_by=None, actor="cli")
    assert (await bearer(stack, token).get("/api/read/status")).status_code == 200


async def test_checking_a_server_through_a_token_records_nothing(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    await with_agent(stack, client)
    created = (await client.post("/api/access-tokens", json={"label": "x"})).json()
    reader = bearer(stack, created["token"])
    checked = await reader.get("/api/read/servers/this-server/check")
    assert checked.status_code == 200, checked.text
    assert checked.json()["ok"] is True
    assert (await reader.get("/api/read/servers/this-server/load")).status_code == 200
    servers = (await client.get("/api/servers")).json()
    assert all(s["verified_at"] is None for s in servers)  # reading never marks a server
    assert "server.verify" not in (await client.get("/api/audit")).text
