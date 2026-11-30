"""A crashed model's container is restarted by itself, a few times (off by default)."""

import asyncio
from collections.abc import Callable

import pytest

from llm_manager.db.models import ManagedModel
from llm_manager.engine import manager as manager_module
from llm_manager.services.models import ModelStore
from tests.conftest import PORTS, Stack, StackFactory, model_state
from tests.fakes import FakeAgent
from tests.test_containers import admin, settle, with_agent

CRASHED = "b"
CONTAINER = "vllm-b"


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manager_module, "_AUTO_RESTART_GAP_S", 0.05)


def kinds(stack: Stack) -> list[str]:
    return [e.kind for e in stack.container.manager.events]


def restarts(agent: FakeAgent) -> list[tuple[str, str]]:
    return [call for call in agent.calls if call == ("restart", CONTAINER)]


async def crashed(stack: Stack) -> FakeAgent:
    """A model linked to its container; the container dies without anybody asking."""
    client = await admin(stack)
    agent = await with_agent(stack, client)
    assert (await client.patch(f"/api/models/{CRASHED}", json={"container": CONTAINER})).is_success
    agent._set_running(CONTAINER, running=False)
    return agent


async def until(condition: Callable[[], bool], seconds: float = 6.0) -> None:
    for _ in range(int(seconds / 0.05)):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("gave up waiting")


async def test_a_crashed_model_stays_down_by_default(make_stack: StackFactory) -> None:
    stack = await make_stack()
    agent = await crashed(stack)
    await until(lambda: model_state(stack, CRASHED) == "down")  # a sleeping model is checked often
    await asyncio.sleep(0.6)  # and many more reaper rounds pass
    assert restarts(agent) == []  # automatic restarts are off until the admins ask for them


async def test_automatic_restart_brings_a_crashed_model_back_and_says_so(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(auto_restart_max=2)
    agent = await crashed(stack)
    await until(lambda: "auto_restart" in kinds(stack))
    await settle(stack, CRASHED, "asleep")  # a fresh container starts awake; it is put to sleep
    assert len(restarts(agent)) == 1
    assert stack.ledger.violations == []
    status = stack.container.manager.status()[CRASHED]
    assert status.auto_restarts == 1


async def test_it_gives_up_after_the_allowed_number_of_tries(make_stack: StackFactory) -> None:
    stack = await make_stack(auto_restart_max=2)
    agent = await crashed(stack)
    original = agent._set_running

    def never_better(name: str, *, running: bool, fresh: bool = False) -> dict[str, object]:
        container = original(name, running=running, fresh=fresh)
        if running:
            stack.dispatch.down.add(PORTS[CRASHED])  # it crashes again at once
        return container

    agent._set_running = never_better  # type: ignore[method-assign]
    await until(lambda: "restart_gave_up" in kinds(stack))
    await asyncio.sleep(0.4)
    assert len(restarts(agent)) == 2
    assert kinds(stack).count("auto_restart") == 2
    assert kinds(stack).count("restart_gave_up") == 1  # said once


async def test_a_container_a_person_stopped_is_not_restarted(make_stack: StackFactory) -> None:
    stack = await make_stack(auto_restart_max=2)
    client = await admin(stack)
    agent = await with_agent(stack, client)
    await client.patch(f"/api/models/{CRASHED}", json={"container": CONTAINER})
    assert (await client.post(f"/api/servers/this-server/containers/{CONTAINER}/stop")).is_success
    await asyncio.sleep(0.6)
    assert model_state(stack, CRASHED) == "down"
    assert restarts(agent) == []  # stopping it was a decision, not a crash

    assert (await client.post(f"/api/servers/this-server/containers/{CONTAINER}/start")).is_success
    await settle(stack, CRASHED, "asleep")


async def test_a_stop_by_a_person_is_remembered_when_wakeful_restarts(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(auto_restart_max=2)
    manager = stack.container.manager
    client = await admin(stack)
    agent = await with_agent(stack, client)
    await client.patch(f"/api/models/{CRASHED}", json={"container": CONTAINER})
    assert (await client.post(f"/api/servers/this-server/containers/{CONTAINER}/stop")).is_success
    assert (await ManagedModel.get(name=CRASHED)).stopped_by_admin is True
    assert await ModelStore.stopped_by_admin() == {CRASHED}

    # Wakeful is restarted: the scheduler starts with a clean memory and reads the database.
    manager.hold(CRASHED, False)
    assert manager.models[CRASHED].held is False
    await ModelStore.restore_holds(manager)
    assert manager.models[CRASHED].held is True
    await asyncio.sleep(0.6)
    assert restarts(agent) == []  # still a decision, not a crash

    assert (await client.post(f"/api/servers/this-server/containers/{CONTAINER}/start")).is_success
    assert (await ManagedModel.get(name=CRASHED)).stopped_by_admin is False
    assert await ModelStore.stopped_by_admin() == set()


async def test_restoring_holds_ignores_a_model_that_is_gone(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await ManagedModel.filter(name=CRASHED).update(stopped_by_admin=True)
    stack.container.manager.models.pop(CRASHED)  # the database knows more than the scheduler
    await ModelStore.restore_holds(stack.container.manager)  # must not raise
