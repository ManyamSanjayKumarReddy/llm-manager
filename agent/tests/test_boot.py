"""After the machine boots, models that share a GPU load one after the other."""

import asyncio
from pathlib import Path

import httpx
import pytest

from tests.conftest import TOKEN
from tests.fakes import FakeDocker, FakeHost
from tests.test_spec import make
from wakeful_agent.app import create_app
from wakeful_agent.boot import BootOrder
from wakeful_agent.settings import Settings


class FakeEngine:
    """vLLM as the boot order sees it: loading takes some questions, then it answers."""

    def __init__(self, docker: FakeDocker) -> None:
        self.docker = docker
        self.loads: dict[int, int] = {}  # port -> questions before it answers
        self.awake: set[int] = set()  # ports whose model is awake
        self.sleeps_fail = False

    def _name(self, port: int) -> str:
        return next(n for n, c in self.docker.containers.items() if c.port == port)

    async def healthy(self, port: int) -> bool:
        if not self.docker.containers[self._name(port)].running:
            return False
        if self.loads.get(port, 0) > 0:
            self.loads[port] -= 1
            return False
        return True

    async def asleep(self, port: int, key: str | None) -> bool | None:
        return port not in self.awake

    async def sleep(self, port: int, key: str | None) -> None:
        if self.sleeps_fail:
            raise httpx.ConnectError("refused")
        self.awake.discard(port)
        self.docker.calls.append(("sleep", self._name(port)))


@pytest.fixture
def engine(docker: FakeDocker) -> FakeEngine:
    return FakeEngine(docker)


@pytest.fixture
def quick(cache_root: Path) -> Settings:
    return Settings(
        token=TOKEN, cache_roots=[cache_root], boot_poll_s=0.001, boot_ready_s=5, boot_window_s=900
    )


async def add(
    docker: FakeDocker, settings: Settings, cache_root: Path, name: str, port: int, gpus: list[int]
) -> None:
    from wakeful_agent.spec import build_run

    await docker.run(build_run(make(cache_root, name=name, port=port, gpus=gpus), settings))


def boot(settings: Settings, docker: FakeDocker, engine: FakeEngine, up: float = 60.0) -> BootOrder:
    return BootOrder(settings, docker, engine, uptime=lambda: up)


def turns(docker: FakeDocker) -> list[tuple[str, str]]:
    return [c for c in docker.calls if c[0] in {"start", "stop", "sleep"}]


async def test_models_on_one_gpu_load_one_at_a_time_in_the_order_they_began(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    for name, port in (("a", 8001), ("b", 8002), ("c", 8003)):
        await add(docker, quick, cache_root, name, port, [0])
        engine.loads[port] = 3
        engine.awake.add(port)
    await boot(quick, docker, engine).run()
    assert turns(docker) == [
        ("stop", "b"),  # b and c would run out of memory next to a, so they wait
        ("stop", "c"),
        ("sleep", "a"),  # a has loaded: asleep, so the next one may take the GPU
        ("start", "b"),
        ("sleep", "b"),
        ("start", "c"),
        ("sleep", "c"),
    ]
    assert all(c.running for c in docker.containers.values())


async def test_a_loaded_awake_model_is_put_to_sleep_and_a_lone_loader_is_left_alone(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    await add(docker, quick, cache_root, "a", 8001, [0])
    await add(docker, quick, cache_root, "b", 8002, [0])
    engine.awake.add(8001)
    engine.loads[8002] = 2  # b is still loading and nothing else competes
    await boot(quick, docker, engine).run()
    assert turns(docker) == [("sleep", "a")]


async def test_models_on_different_gpus_are_not_held_up(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    await add(docker, quick, cache_root, "a", 8001, [0])
    await add(docker, quick, cache_root, "b", 8002, [1])
    engine.loads.update({8001: 2, 8002: 2})
    await boot(quick, docker, engine).run()
    assert turns(docker) == []


async def test_models_that_share_a_gpu_through_a_third_are_one_group(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    await add(docker, quick, cache_root, "a", 8001, [0, 1])
    await add(docker, quick, cache_root, "b", 8002, [1])
    await add(docker, quick, cache_root, "c", 8003, [2])  # alone on its GPU
    engine.loads.update({8001: 1, 8002: 1, 8003: 1})
    await boot(quick, docker, engine).run()
    assert [c[1] for c in turns(docker) if c[0] == "stop"] == ["b"]


async def test_nothing_happens_when_the_agent_starts_long_after_the_machine(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    await add(docker, quick, cache_root, "a", 8001, [0])
    await add(docker, quick, cache_root, "b", 8002, [0])
    engine.loads.update({8001: 5, 8002: 5})
    await boot(quick, docker, engine, up=quick.boot_window_s + 1).run()  # an update, say
    assert turns(docker) == []


async def test_it_can_be_turned_off(
    docker: FakeDocker, engine: FakeEngine, cache_root: Path
) -> None:
    off = Settings(token=TOKEN, cache_roots=[cache_root], boot_order=False)
    await add(docker, off, cache_root, "a", 8001, [0])
    await add(docker, off, cache_root, "b", 8002, [0])
    engine.loads.update({8001: 5, 8002: 5})
    await boot(off, docker, engine).run()
    assert turns(docker) == []


async def test_containers_a_person_stopped_are_left_stopped(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    for name, port in (("a", 8001), ("b", 8002)):
        await add(docker, quick, cache_root, name, port, [0])
    await docker.stop("b")
    docker.calls.clear()
    engine.loads[8001] = 3
    await boot(quick, docker, engine).run()
    assert turns(docker) == []  # b is not live, so it is not part of the order
    assert not docker.containers["b"].running


async def test_a_model_that_never_finishes_loading_is_stopped_and_the_next_gets_its_turn(
    docker: FakeDocker, engine: FakeEngine, cache_root: Path
) -> None:
    tight = Settings(token=TOKEN, cache_roots=[cache_root], boot_poll_s=0.01, boot_ready_s=0.05)
    for name, port in (("a", 8001), ("b", 8002), ("c", 8003)):
        await add(docker, tight, cache_root, name, port, [0])
    engine.loads.update({8001: 10**9, 8002: 1, 8003: 1})  # a never answers
    await boot(tight, docker, engine).run()
    assert turns(docker) == [
        ("stop", "b"),
        ("stop", "c"),
        ("stop", "a"),  # gave up on a
        ("start", "b"),
        ("sleep", "b"),
        ("start", "c"),
        ("sleep", "c"),
    ]


async def test_a_model_that_cannot_be_put_to_sleep_does_not_stop_the_others(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    for name, port in (("a", 8001), ("b", 8002)):
        await add(docker, quick, cache_root, name, port, [0])
        engine.loads[port] = 1
    engine.sleeps_fail = True
    await boot(quick, docker, engine).run()
    assert ("start", "b") in turns(docker)


async def test_a_waiting_model_cannot_be_started_by_hand_and_a_stop_cancels_its_turn(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    for name, port in (("a", 8001), ("b", 8002), ("c", 8003)):
        await add(docker, quick, cache_root, name, port, [0])
    engine.loads.update({8001: 60, 8002: 1, 8003: 1})
    order = boot(quick, docker, engine)
    app = create_app(quick, docker, FakeHost(), order)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://agent",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        running = asyncio.create_task(order.run())
        for _ in range(500):
            if order.is_waiting("b") and order.is_waiting("c"):
                break
            await asyncio.sleep(0.001)
        assert order.is_waiting("b")
        for verb in ("start", "restart"):
            refused = await client.post(f"/containers/b/{verb}")
            assert refused.status_code == 409
            assert "waiting for its turn" in refused.json()["detail"]
        assert (await client.post("/containers/c/stop")).status_code == 200
        assert not order.is_waiting("c")
        await running
    assert not docker.containers["c"].running  # stopped by a person: never started by the order
    assert docker.containers["b"].running  # b still got its turn
    assert ("start", "c") not in turns(docker)


async def test_the_agent_says_which_containers_are_waiting(
    docker: FakeDocker, engine: FakeEngine, quick: Settings, cache_root: Path
) -> None:
    for name, port in (("a", 8001), ("b", 8002)):
        await add(docker, quick, cache_root, name, port, [0])
    engine.loads.update({8001: 80, 8002: 1})
    order = boot(quick, docker, engine)
    app = create_app(quick, docker, FakeHost(), order)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://agent",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as client:
        running = asyncio.create_task(order.run())
        for _ in range(500):
            if order.is_waiting("b"):
                break
            await asyncio.sleep(0.001)
        one = (await client.get("/containers/b")).json()
        listed = {
            c["name"]: c["waiting_for_turn"] for c in (await client.get("/containers")).json()
        }
        await running
        later = (await client.get("/containers/b")).json()
    assert one["waiting_for_turn"] is True
    assert listed == {"a": False, "b": True}
    assert later["waiting_for_turn"] is False  # it had its turn
