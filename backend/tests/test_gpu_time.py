"""GPU time: how long each model held its GPUs, and how much of that it was working."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from llm_manager.core.models_config import ModelSpec
from llm_manager.core.settings import Settings
from llm_manager.db.models import GpuTimeHourly
from llm_manager.engine.states import ModelRuntime, State
from llm_manager.services.maintenance import cleanup
from tests.conftest import StackFactory, eventually, until_busy


def _model(gpus: set[int]) -> ModelRuntime:
    return ModelRuntime("m", ModelSpec(url="http://127.0.0.1:9000", gpus=frozenset(gpus)))


def test_time_counts_while_a_model_holds_its_gpus(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [100.0]
    monkeypatch.setattr("llm_manager.engine.states.time.monotonic", lambda: now[0])
    model = _model({0, 1})
    model.take_gpu_time()

    def at(second: float) -> None:
        now[0] = second

    at(110)  # down until here: no GPU time
    model.state = State.ASLEEP
    at(120)  # asleep: none either
    model.state = State.WAKING
    at(121)
    model.state = State.AWAKE
    at(123)
    model.inflight += 1
    at(126)
    model.inflight += 1  # a second request at the same time does not count twice
    at(128)
    model.inflight = 0
    at(130)
    model.state = State.SLEEPING
    at(131)
    model.state = State.ASLEEP
    at(500)

    used = model.take_gpu_time()
    assert (used.awake, used.busy) == (11, 5)  # 120 to 131, and 123 to 128
    assert (used.gpu, used.busy_gpu) == (22, 10)  # on two GPUs
    assert model.take_gpu_time().awake == 0  # collected once


def test_collecting_in_the_middle_loses_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr("llm_manager.engine.states.time.monotonic", lambda: now[0])
    model = _model({0})
    model.state = State.AWAKE
    now[0] = 30
    first = model.take_gpu_time()
    now[0] = 45
    model.state = State.ASLEEP
    now[0] = 90
    assert first.awake + model.take_gpu_time().awake == 45


async def test_gpu_time_is_written_down_and_reported(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    token = await stack.api_key()
    manager = stack.container.manager
    gate = asyncio.Event()
    stack.fakes["a"].gate = (gate, 0)
    request = asyncio.ensure_future(stack.chat(token, "a"))
    await until_busy(stack, "a")
    await asyncio.sleep(0.3)
    gate.set()
    assert (await request).status_code == 200
    await asyncio.sleep(0.2)  # awake with nothing to do
    manager.collect_gpu_time()
    await asyncio.sleep(0.1)
    manager.collect_gpu_time()  # the same day adds up in one row

    async def written() -> bool:
        rows = await GpuTimeHourly.filter(model="a")  # two only if the hour turned meanwhile
        return sum(row.awake_ms for row in rows) >= 550

    await eventually(written)
    client = await stack.login()
    gpu = (await client.get("/api/usage?days=7")).json()["gpu"]
    used = {m["model"]: m for m in gpu["models"]}  # others: only while found awake at startup
    entry = used["a"]
    assert 0.25 <= entry["busy_s"] < entry["awake_s"]
    assert entry["gpu_s"] == pytest.approx(
        entry["awake_s"] * len(manager.models["a"].spec.gpus), abs=0.01
    )
    assert len(gpu["daily"]) == 7
    assert gpu["gpu_s"] == pytest.approx(sum(m["gpu_s"] for m in used.values()))


async def test_old_gpu_time_is_cleared_with_the_other_totals(db: None) -> None:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    for hour in (now, now - timedelta(days=800)):
        await GpuTimeHourly.create(hour=hour, model="a", awake_ms=1, gpu_ms=1)
    await cleanup(Settings(secret_key="x" * 40, database_url="postgres://u:p@localhost/d"))
    assert [row.hour for row in await GpuTimeHourly.all()] == [now]
