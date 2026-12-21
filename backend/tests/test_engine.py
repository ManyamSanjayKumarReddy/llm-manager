"""The wake/sleep engine, exercised through the real HTTP API."""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable

import httpx

from llm_manager.engine.states import State
from tests.conftest import PORTS, Stack, StackFactory, eventually, model_state, until_busy


async def test_startup_puts_everything_to_sleep(make_stack: StackFactory) -> None:
    stack = await make_stack()
    assert {model_state(stack, n) for n in "abc"} == {"asleep"}
    # "d" is a running container nobody registered: the router must leave it alone
    assert stack.ledger.awake == {"d"}


async def test_wake_on_demand_then_idle_sleep(make_stack: StackFactory) -> None:
    stack = await make_stack(idle_minutes=0.005)  # 0.3 seconds
    token = await stack.api_key()
    response = await stack.chat(token, "a")
    assert response.status_code == 200
    assert response.json()["served_by"] == "a"
    assert model_state(stack, "a") == "awake"
    await asyncio.sleep(0.8)
    assert model_state(stack, "a") == "asleep"
    assert stack.ledger.violations == []


async def test_served_name_is_sent_to_the_backend(make_stack: StackFactory) -> None:
    stack = await make_stack()
    token = await stack.api_key()
    await stack.chat(token, "a")
    assert stack.fakes["a"].last_model == "org/a"
    assert (await stack.chat(token, "org/a")).status_code == 200  # vLLM's own name also works


async def test_swap_waits_for_running_requests(make_stack: StackFactory) -> None:
    stack = await make_stack()
    token = await stack.api_key()
    slow = asyncio.create_task(stack.chat(token, "a", work_s=0.5))
    await until_busy(stack, "a")
    started = time.monotonic()
    response = await stack.chat(token, "b")  # shares GPU 0 with a: must wait for it
    assert response.status_code == 200
    assert response.json()["served_by"] == "b"
    assert time.monotonic() - started >= 0.3
    assert (await slow).status_code == 200
    assert stack.ledger.violations == []


async def test_models_on_different_gpus_stay_awake_together(make_stack: StackFactory) -> None:
    stack = await make_stack()
    token = await stack.api_key()
    assert (await stack.chat(token, "b")).status_code == 200
    assert (await stack.chat(token, "c")).status_code == 200
    assert model_state(stack, "b") == model_state(stack, "c") == "awake"
    assert stack.ledger.violations == []


async def test_big_model_evicts_both_small_ones(make_stack: StackFactory) -> None:
    stack = await make_stack()
    token = await stack.api_key()
    await stack.chat(token, "b")
    await stack.chat(token, "c")
    assert (await stack.chat(token, "a")).status_code == 200
    assert [model_state(stack, n) for n in "abc"] == ["awake", "asleep", "asleep"]
    assert stack.ledger.violations == []


async def test_streaming_is_passed_through(make_stack: StackFactory) -> None:
    stack = await make_stack()
    response = await stack.chat(await stack.api_key(), "a", stream=True)
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "chunk0" in response.text
    assert "[DONE]" in response.text


async def test_random_traffic_never_breaks_a_rule(make_stack: StackFactory) -> None:
    stack = await make_stack(idle_minutes=0.003, min_awake_s=0.05)
    token = await stack.api_key()
    rng = random.Random(7)

    async def one() -> int:
        await asyncio.sleep(rng.random())
        response = await stack.chat(token, rng.choice("abc"), work_s=rng.random() * 0.05)
        return response.status_code

    codes = await asyncio.gather(*(one() for _ in range(80)))
    assert codes.count(200) == 80
    assert stack.ledger.violations == []
    assert all(m.inflight == 0 for m in stack.container.manager.models.values())


async def test_a_waiting_model_is_not_starved(make_stack: StackFactory) -> None:
    stack = await make_stack(min_awake_s=0.2)
    token = await stack.api_key()
    stop = False

    async def hammer_b() -> None:  # a constant stream of requests keeps b busy
        while not stop:
            await stack.chat(token, "b", work_s=0.05)

    hammers = [asyncio.create_task(hammer_b()) for _ in range(4)]
    await asyncio.sleep(0.3)
    started = time.monotonic()
    response = await stack.chat(token, "a")  # needs both GPUs while b is hammered
    waited = time.monotonic() - started
    stop = True
    await asyncio.gather(*hammers)
    assert response.status_code == 200
    assert waited < 3.0
    assert stack.ledger.violations == []


async def test_queue_timeout_gives_503_with_retry_after(make_stack: StackFactory) -> None:
    stack = await make_stack(queue_timeout_s=0.3)
    token = await stack.api_key()
    slow = asyncio.create_task(stack.chat(token, "a", work_s=1.5))
    await until_busy(stack, "a")
    response = await stack.chat(token, "b")
    assert response.status_code == 503
    assert "retry-after" in response.headers
    assert response.json()["error"]["code"] == "model_unavailable"  # OpenAI-style error body
    assert stack.container.manager.models["b"].rejected == 1
    assert (await slow).status_code == 200


async def test_a_failed_wake_gives_503_and_then_recovers(make_stack: StackFactory) -> None:
    stack = await make_stack()
    token = await stack.api_key()
    stack.fakes["b"].fail_wake = True
    assert (await stack.chat(token, "b")).status_code == 503
    assert model_state(stack, "b") != "waking"
    stack.fakes["b"].fail_wake = False
    assert (await stack.chat(token, "b")).status_code == 200


async def test_backend_errors_are_counted_and_passed_through(make_stack: StackFactory) -> None:
    stack = await make_stack()
    response = await stack.chat(await stack.api_key(), "a", fail=True)
    assert response.status_code == 500  # the model's own error is not rewritten
    model = stack.container.manager.models["a"]
    assert (model.requests, model.errors) == (1, 1)


async def test_requests_wait_for_the_startup_check_instead_of_failing(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    manager = stack.container.manager
    token = await stack.api_key()
    stack.fakes["a"].sleep_s = 0.4  # a slow startup check: a is awake and must be put to sleep
    stack.fakes["a"].sleeping = False
    stack.ledger.wake("a")
    manager._starting = True  # as right after a restart: the app is up, the check is running
    request = asyncio.create_task(stack.chat(token, "a"))
    await asyncio.sleep(0.15)
    assert not request.done()  # waiting, not rejected with "backend is down"
    startup = asyncio.create_task(manager.startup())
    response = await request
    await startup
    assert response.status_code == 200
    assert stack.ledger.violations == []


async def test_a_stopped_container_is_noticed_while_the_model_is_asleep(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    assert model_state(stack, "a") == "asleep"
    stack.dispatch.down.add(PORTS["a"])  # someone ran `docker stop`, or the engine crashed
    await eventually(_is(stack, "a", "down"))
    token = await stack.api_key()
    assert (
        await stack.chat(token, "a")
    ).status_code == 503  # told so at once, not after a failed wake
    stack.dispatch.down.discard(PORTS["a"])  # container started again: it comes up asleep
    await eventually(_is(stack, "a", "asleep"))
    assert (await stack.chat(token, "a")).status_code == 200


async def test_a_container_that_restarted_awake_is_put_back_to_sleep(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    stack.dispatch.down.add(PORTS["b"])
    await eventually(_is(stack, "b", "down"))
    fake = stack.fakes["b"]
    fake.sleeping = False  # a fresh vLLM container starts awake and holds GPU memory
    stack.ledger.wake("b")
    stack.dispatch.down.discard(PORTS["b"])
    await eventually(_is(stack, "b", "asleep"))
    assert fake.sleeping
    assert stack.ledger.violations == []


async def test_a_model_that_woke_behind_our_back_is_put_back_to_sleep(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    stack.fakes["c"].sleeping = False  # e.g. a restart between two checks
    stack.ledger.wake("c")
    await eventually(_is(stack, "c", "asleep"))
    await eventually(_sleeping(stack, "c"))


def _is(stack: Stack, name: str, state: str) -> Callable[[], Awaitable[bool]]:
    async def check() -> bool:
        return model_state(stack, name) == state

    return check


def _sleeping(stack: Stack, name: str) -> Callable[[], Awaitable[bool]]:
    async def check() -> bool:
        return stack.fakes[name].sleeping

    return check


def _kinds(stack: Stack, kind: str) -> list[str]:
    return [e.model or "" for e in stack.container.manager.events if e.kind == kind]


async def test_a_single_missed_health_check_does_not_mark_a_model_down(
    make_stack: StackFactory,
) -> None:
    """A loaded server can miss one answer; that must not make requests fail with a 503."""
    stack = await make_stack()
    fake = stack.fakes["a"]
    fake.fail_is_sleeping = 1

    async def missed() -> bool:
        return fake.fail_is_sleeping == 0

    await eventually(missed, timeout_s=4.0)  # the sweep has asked, and was not answered
    await asyncio.sleep(0.3)  # time for the retries
    assert model_state(stack, "a") == "asleep"
    assert "a" not in _kinds(stack, "went_down")
    assert (await stack.chat(await stack.api_key(), "a")).status_code == 200


async def test_repeated_missed_health_checks_do_mark_a_model_down(make_stack: StackFactory) -> None:
    stack = await make_stack()
    stack.fakes["a"].fail_is_sleeping = 1000
    await eventually(_is(stack, "a", "down"), timeout_s=5.0)
    assert "a" in _kinds(stack, "went_down")


async def test_a_request_for_a_down_model_checks_whether_it_is_back(
    make_stack: StackFactory,
) -> None:
    """No waiting for the next sweep: a model wrongly (or no longer) down is served at once."""
    stack = await make_stack(reaper_interval_s=60)  # the sweep will not get there first
    model = stack.container.manager.models["a"]
    model.state = State.DOWN  # marked down; the container is fine
    model.checked_at = float("-inf")  # and nobody asked it for a while
    response = await stack.chat(await stack.api_key(), "a")
    assert response.status_code == 200
    assert "a" in _kinds(stack, "back_online")


async def test_a_request_for_a_really_down_model_is_still_refused_at_once(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(reaper_interval_s=60)
    model = stack.container.manager.models["a"]
    model.state = State.DOWN
    model.checked_at = float("-inf")
    stack.dispatch.down.add(PORTS["a"])
    started = time.monotonic()
    assert (await stack.chat(await stack.api_key(), "a")).status_code == 503
    assert time.monotonic() - started < 2.0


async def test_an_awake_model_whose_container_stops_is_marked_down(
    make_stack: StackFactory,
) -> None:
    """It never goes idle under traffic, so the idle sleep would never notice (2026-12-03)."""
    stack = await make_stack()
    token = await stack.api_key()
    assert (await stack.chat(token, "a")).status_code == 200
    assert model_state(stack, "a") == "awake"
    stack.dispatch.down.add(PORTS["a"])  # the engine crashed and took the container with it
    await eventually(_is(stack, "a", "down"), timeout_s=4.0)
    assert "a" in _kinds(stack, "went_down")
    assert (await stack.chat(token, "a")).status_code == 503  # a clean 503 at once
    stack.dispatch.down.discard(PORTS["a"])  # restarted: comes up and is adopted
    await eventually(_is(stack, "a", "asleep"))
    assert (await stack.chat(token, "a")).status_code == 200
    assert stack.ledger.violations == []


async def test_a_failed_request_checks_an_awake_model_at_once(make_stack: StackFactory) -> None:
    stack = await make_stack(reaper_interval_s=60)  # the sweep will not get there first
    token = await stack.api_key()
    assert (await stack.chat(token, "a")).status_code == 200
    stack.dispatch.down.add(PORTS["a"])
    assert (await stack.chat(token, "a")).status_code >= 500  # the request itself fails
    await eventually(_is(stack, "a", "down"), timeout_s=3.0)
    assert "a" in _kinds(stack, "went_down")


async def test_one_missed_check_does_not_mark_an_awake_model_down(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    token = await stack.api_key()
    assert (await stack.chat(token, "a")).status_code == 200
    fake = stack.fakes["a"]
    fake.fail_is_sleeping = 1

    async def missed() -> bool:
        return fake.fail_is_sleeping == 0

    await eventually(missed, timeout_s=4.0)
    await asyncio.sleep(0.3)  # time for the retries
    assert model_state(stack, "a") == "awake"
    assert "a" not in _kinds(stack, "went_down")


async def test_a_model_wrongly_marked_down_while_serving_is_not_put_to_sleep(
    make_stack: StackFactory,
) -> None:
    """Coming back with requests still running on it, it must stay awake: sleeping kills them."""
    stack = await make_stack(reaper_interval_s=60)
    manager = stack.container.manager
    model = await manager.acquire("a")  # a request is running
    assert model.state is State.AWAKE
    model.state = State.DOWN
    model.checked_at = float("-inf")
    await manager.reap_once()  # finds the container fine and awake
    assert model.state is State.AWAKE
    assert not stack.fakes["a"].sleeping
    manager.release(model)
    assert stack.ledger.violations == []


async def _check_now(stack: Stack, name: str) -> None:
    """One health check of an awake model, as the sweep runs it."""
    manager = stack.container.manager
    model = manager.models[name]
    model.reprobing = True
    await manager._recheck_awake(model)


async def _silent_while_serving(
    stack: Stack, *, counters: str = "live"
) -> tuple[asyncio.Task[httpx.Response], asyncio.Event]:
    """A request running on "a", which then leaves health checks unanswered."""
    token = await stack.api_key()
    gate = asyncio.Event()
    fake = stack.fakes["a"]
    fake.gate, fake.counters = (gate, 0), counters
    slow = asyncio.create_task(stack.chat(token, "a"))
    await until_busy(stack, "a")
    stack.dispatch.silent.add(PORTS["a"])
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "awake"
    return slow, gate


def _long_ago(stack: Stack, name: str) -> None:
    """Make the last progress older than any patience."""
    model = stack.container.manager.models[name]
    assert model.progress_at is not None
    model.progress_at -= 3600


async def test_a_silent_model_that_still_processes_tokens_is_busy_however_long(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(reaper_interval_s=60)
    slow, gate = await _silent_while_serving(stack)
    _long_ago(stack, "a")
    await _check_now(stack, "a")  # the token total has moved since the last look
    assert model_state(stack, "a") == "awake"
    gate.set()
    assert (await slow).status_code == 200
    assert stack.ledger.violations == []


async def test_a_silent_model_that_processes_nothing_is_hung_and_its_requests_end(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(reaper_interval_s=60)
    slow, _gate = await _silent_while_serving(stack, counters="frozen")
    _long_ago(stack, "a")
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "down"
    assert "a" in _kinds(stack, "went_down")
    answer = await asyncio.wait_for(slow, 5)  # nobody opened the gate: Wakeful ended it
    assert answer.status_code == 502
    assert "stopped responding" in answer.text
    assert stack.container.manager.models["a"].inflight == 0


async def test_a_hung_stream_ends_with_an_error_event(make_stack: StackFactory) -> None:
    stack = await make_stack(reaper_interval_s=60)
    token = await stack.api_key()
    fake = stack.fakes["a"]
    fake.stream_for = lambda _: [b"data: one\n\n", b"data: two\n\n", b"data: [DONE]\n\n"]
    fake.gate, fake.counters = (asyncio.Event(), 1), "frozen"
    request = asyncio.create_task(stack.chat(token, "a", stream=True))
    await until_busy(stack, "a")
    await asyncio.sleep(0.2)  # the first event is on its way
    stack.dispatch.silent.add(PORTS["a"])
    await _check_now(stack, "a")
    _long_ago(stack, "a")
    await _check_now(stack, "a")
    answer = await asyncio.wait_for(request, 5)
    assert "data: one" in answer.text
    assert "stopped responding" in answer.text
    assert answer.text.rstrip().endswith("data: [DONE]")


async def test_a_finished_request_counts_as_progress(make_stack: StackFactory) -> None:
    stack = await make_stack(reaper_interval_s=60)
    slow, gate = await _silent_while_serving(stack, counters="frozen")
    _long_ago(stack, "a")
    stack.container.manager.models["a"].finished_at = time.monotonic()
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "awake"
    gate.set()
    assert (await slow).status_code == 200


async def test_a_silent_model_is_marked_down_once_its_requests_have_ended(
    make_stack: StackFactory,
) -> None:
    """Running requests excuse the silence, however long; nothing else does."""
    stack = await make_stack(reaper_interval_s=60)
    token = await stack.api_key()
    gate = asyncio.Event()
    stack.fakes["a"].gate = (gate, 0)
    slow = asyncio.create_task(stack.chat(token, "a"))
    await until_busy(stack, "a")
    stack.dispatch.silent.add(PORTS["a"])
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "awake"
    gate.set()
    assert (await slow).status_code == 200
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "down"


async def test_an_idle_model_that_does_not_answer_is_marked_down(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(reaper_interval_s=60)
    assert (await stack.chat(await stack.api_key(), "a")).status_code == 200
    stack.dispatch.silent.add(PORTS["a"])
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "down"


async def test_a_busy_model_that_refuses_the_connection_is_marked_down(
    make_stack: StackFactory,
) -> None:
    """A stopped container refuses: no patience, whatever was running on it."""
    stack = await make_stack(reaper_interval_s=60)
    token = await stack.api_key()
    gate = asyncio.Event()
    stack.fakes["a"].gate = (gate, 0)
    slow = asyncio.create_task(stack.chat(token, "a"))
    await until_busy(stack, "a")
    stack.dispatch.down.add(PORTS["a"])
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "down"
    gate.set()
    await slow


async def test_checks_that_never_left_wakeful_do_not_mark_an_awake_model_down(
    make_stack: StackFactory,
) -> None:
    """All connections in use (2026-12-21): that says nothing about the model, so it stays up."""
    stack = await make_stack(reaper_interval_s=60)
    assert (await stack.chat(await stack.api_key(), "a")).status_code == 200
    stack.dispatch.pool_full.add(PORTS["a"])
    await _check_now(stack, "a")
    assert model_state(stack, "a") == "awake"
    assert "a" not in _kinds(stack, "went_down")


async def test_checks_that_never_left_wakeful_do_not_mark_a_sleeping_model_down(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack(reaper_interval_s=60)
    stack.dispatch.pool_full.add(PORTS["a"])
    await stack.container.manager._recheck_asleep(stack.container.manager.models["a"])
    assert model_state(stack, "a") == "asleep"
    assert "a" not in _kinds(stack, "went_down")
