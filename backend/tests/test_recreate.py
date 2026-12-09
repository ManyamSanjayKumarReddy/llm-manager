"""Recreating a container with changed settings, through its server's agent."""

import asyncio

from llm_manager.db.models import AuditLog, ManagedModel, Role
from tests.conftest import StackFactory, model_state, until_busy
from tests.test_containers import LONG, admin, body, with_agent

BASE = "/api/servers/this-server/containers"


async def test_the_settings_of_a_container_are_shown_without_its_secrets(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    agent.secrets["vllm-b"] = {"api_key": "sk-secret-value"}
    shown = await client.get(f"{BASE}/vllm-b/settings")
    assert shown.status_code == 200
    assert shown.json()["has_api_key"] is True
    assert shown.json()["has_hf_token"] is False
    assert "sk-secret-value" not in shown.text
    assert (await client.get(f"{BASE}/ghost/settings")).status_code == 404


async def test_a_recreated_container_keeps_its_model_and_comes_back_serving(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    token = await stack.api_key()
    assert (await stack.chat(token, "b")).status_code == 200

    response = await client.post(
        f"{BASE}/vllm-b/recreate", json={"max_model_len": 4096, "extra_args": "--dtype auto"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["registered_as"] == "b"
    assert agent.recreated == [{"max_model_len": 4096, "extra_args": "--dtype auto"}]
    assert model_state(stack, "b") == "awake"  # the fresh container came back awake, as believed
    assert (await stack.chat(token, "b")).status_code == 200
    assert stack.ledger.violations == []
    assert await ManagedModel.filter(name="b").count() == 1  # still registered, not duplicated


async def test_only_the_fields_sent_reach_the_agent_and_null_means_clear(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    await client.post(f"{BASE}/vllm-d/recreate", json={"memory_gb": None, "tool_calling": False})
    assert agent.recreated == [{"memory_gb": None, "tool_calling": False}]


async def test_a_new_api_key_is_stored_for_the_model_and_never_echoed(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    response = await client.post(f"{BASE}/vllm-b/recreate", json={"api_key": "sk-brand-new-key"})
    assert response.status_code == 200
    assert "sk-brand-new-key" not in response.text
    assert agent.recreated == [{"api_key": "sk-brand-new-key"}]  # the agent needs it
    row = await ManagedModel.get(name="b")
    assert row.backend_api_key == "sk-brand-new-key"  # so Wakeful calls the new container with it
    audit = [e async for e in AuditLog.filter(action="container.recreate")]
    assert [e.detail for e in audit] == ["api_key"]  # which field, never its value
    assert "sk-brand-new-key" not in str([e.detail for e in await AuditLog.all()])

    await client.post(f"{BASE}/vllm-b/recreate", json={"api_key": None})
    assert (await ManagedModel.get(name="b")).backend_api_key is None


async def test_a_key_that_is_not_sent_is_left_alone(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    await with_agent(stack, client)
    await ManagedModel.filter(name="b").update(backend_api_key="keep-me")
    await client.post(f"{BASE}/vllm-b/recreate", json={"max_num_seqs": 2})
    assert (await ManagedModel.get(name="b")).backend_api_key == "keep-me"


async def test_a_container_is_not_recreated_while_its_model_is_busy(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    token = await stack.api_key()
    running = asyncio.create_task(stack.chat(token, "b", work_s=LONG))
    await until_busy(stack, "b")
    refused = await client.post(f"{BASE}/vllm-b/recreate", json={"max_num_seqs": 2})
    assert refused.status_code == 422
    assert "wait until it is idle" in refused.json()["detail"]
    assert agent.recreated == []
    assert model_state(stack, "b") == "awake"
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


async def test_a_container_that_could_not_be_recreated_is_reported_and_its_model_survives(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    agent.recreate_fails = True
    failed = await client.post(f"{BASE}/vllm-b/recreate", json={"max_num_seqs": 2})
    assert failed.status_code == 503
    assert "no such device" in failed.text
    assert await ManagedModel.filter(name="b").count() == 1
    assert await AuditLog.filter(action="container.recreate").count() == 0  # nothing happened


async def test_bad_changes_are_refused_before_the_agent_is_asked(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    for bad in (
        {},  # nothing to change
        {"name": "other"},
        {"port": 9999},
        {"gpus": [0]},
        {"memory_share": 5},
        {"max_model_len": 10},
        {"tool_parser": "Bad Parser"},
        {"image": "x" * 300},
    ):
        response = await client.post(f"{BASE}/vllm-b/recreate", json=bad)
        assert response.status_code == 422, bad
    assert agent.recreated == []


async def test_tool_calling_with_the_openai_parser_needs_an_image_from_0_10_2(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)  # its containers run vllm-openai:v0.10.1
    for url in (f"{BASE}/vllm-d/recreate", f"{BASE}/vllm-d/recreate/preview"):
        refused = await client.post(url, json={"tool_calling": True})
        assert refused.status_code == 422, url
        assert "0.10.2" in refused.text
    allowed = await client.post(
        f"{BASE}/vllm-d/recreate",
        json={"tool_calling": True, "image": "vllm/vllm-openai:v0.10.2"},
    )
    assert allowed.status_code == 200
    assert len(agent.recreated) == 1


async def test_the_preview_changes_nothing(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    shown = await client.post(f"{BASE}/vllm-b/recreate/preview", json={"max_num_seqs": 2})
    assert shown.status_code == 200
    assert "--name vllm-b" in shown.json()["command"]
    assert agent.previewed == {"max_num_seqs": 2}
    assert agent.recreated == []
    assert agent.calls == []


async def test_a_new_image_outside_the_allowlist_is_refused_by_the_agent(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    await with_agent(stack, client)
    refused = await client.post(f"{BASE}/vllm-b/recreate", json={"image": "evil/image:1"})
    assert refused.status_code == 422


async def test_only_admins_can_recreate_or_read_settings(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    await stack.create_user("viewer1", Role.VIEWER, "a-long-enough-password-1")
    viewer = await stack.login("viewer1", "a-long-enough-password-1")
    assert (await viewer.get(f"{BASE}/vllm-b/settings")).status_code == 403
    assert (
        await viewer.post(f"{BASE}/vllm-b/recreate", json={"max_num_seqs": 2})
    ).status_code == 403
    assert (await viewer.post(f"{BASE}/vllm-b/recreate/preview", json={})).status_code == 403
    assert agent.recreated == []


async def test_creating_a_container_still_works_next_to_recreating(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    await with_agent(stack, client)
    created = await client.post(BASE, json=body())
    assert created.status_code == 201
    response = await client.post(f"{BASE}/vllm-new/recreate", json={"max_num_seqs": 3})
    assert response.status_code == 200
