"""Stopped requests: held and run again, carried on mid-stream, or held back until complete."""

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from llm_manager.api.routers import proxy
from llm_manager.db.models import RequestLog
from tests.conftest import Stack, StackFactory, eventually
from tests.test_continuation import chat

LOW, HIGH = "b", "a"  # they share GPU 0; `a` has the higher priority
SERVED_LOW = f"org/{LOW}"
TOOLS = [{"type": "function", "function": {"name": "f", "parameters": {}}}]


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proxy, "_KEEPALIVE_S", 0.1)


async def until(condition: Callable[[], bool], seconds: float = 8.0) -> None:
    for _ in range(int(seconds / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("gave up waiting")


def ev(*events: bytes) -> list[bytes]:
    return [event + b"\n\n" for event in events]


def usage_event(ident: str, prompt: int, completion: int) -> bytes:
    usage = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }
    return b"data: " + json.dumps({"id": ident, "choices": [], "usage": usage}).encode()


FIRST = ev(
    chat(role=True, content="", ident="A"),
    chat("Hel", ident="A"),
    chat("lo ", ident="A"),
    chat("never sent", ident="A"),
)
SECOND = ev(
    chat(role=True, content="", ident="B"),
    chat("wor", ident="B"),
    chat("ld", ident="B"),
    chat("", finish="stop", ident="B"),
    usage_event("B", 7, 2),
    b"data: [DONE]",
)
ANSWER = ev(
    chat(role=True, content=""),
    chat("Hel"),
    chat("lo "),
    chat("there"),
    chat("", finish="stop"),
    b"data: [DONE]",
)


def words(content: bytes) -> list[str]:
    found = [json.loads(e[6:]) for e in content.split(b"\n\n") if e.startswith(b"data: {")]
    return [
        e["choices"][0]["delta"]["content"]
        for e in found
        if e.get("choices") and e["choices"][0]["delta"].get("content")
    ]


def stop(stack: Stack, name: str = LOW) -> None:
    """What the scheduler does once a higher-priority request has waited long enough."""
    model = stack.container.manager.models[name]
    model.stop_requested = True
    model.preempt_event.set()


async def preempt(stack: Stack) -> object:
    """The high-priority model asks for the GPU while the low one is busy; the low is stopped."""
    manager = stack.container.manager
    waiting = asyncio.create_task(manager.acquire(HIGH))
    await until(lambda: manager.models[HIGH].waiting == 1)
    stop(stack)
    return await asyncio.wait_for(waiting, 10)


def asked(stack: Stack) -> int:
    return len(stack.fakes[LOW].seen)


async def rig(make_stack: StackFactory, **options: object) -> tuple[Stack, str]:
    stack = await make_stack(priorities={HIGH: 5}, min_awake_s=0, **options)
    return stack, await stack.api_key()


def post(stack: Stack, token: str, **body: object) -> asyncio.Task[httpx.Response]:
    return asyncio.create_task(stack.chat(token, LOW, **body))


# ----------------------------------------------------------------- hold and resume


async def test_a_stopped_request_is_held_and_answered_after_the_important_model_is_done(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30)
    manager = stack.container.manager
    gate = asyncio.Event()
    stack.fakes[LOW].gate = (gate, 0)  # nothing comes back yet
    request = post(stack, token)
    await until(lambda: manager.models[LOW].inflight == 1)

    high = await preempt(stack)
    await until(lambda: manager.models[LOW].held_now == 1)
    assert not request.done()  # the client is still waiting; it was not answered with a 503

    gate.set()  # from now on the low model answers
    manager.release(high)  # type: ignore[arg-type]
    answer = await asyncio.wait_for(request, 15)

    assert answer.status_code == 200
    assert asked(stack) == 2  # the same request was sent a second time
    low = manager.models[LOW]
    assert low.held_now == 0
    assert low.resumed == 1
    assert low.inflight == 0
    assert "resumed" in [e.kind for e in manager.events]
    assert stack.ledger.violations == []


async def test_a_request_held_too_long_gets_a_503(make_stack: StackFactory) -> None:
    stack, token = await rig(make_stack, resume_hold_s=1)
    manager = stack.container.manager
    stack.fakes[LOW].gate = (asyncio.Event(), 0)
    request = post(stack, token)
    await until(lambda: manager.models[LOW].inflight == 1)
    high = await preempt(stack)  # and the high one never lets go
    answer = await asyncio.wait_for(request, 15)
    manager.release(high)  # type: ignore[arg-type]

    assert answer.status_code == 503
    assert int(answer.headers["retry-after"]) > 0
    assert "more important model" in answer.text
    assert manager.models[LOW].held_now == 0
    assert manager.models[LOW].resumed == 0
    assert asked(stack) == 1  # never sent again


async def test_with_holding_off_a_stopped_request_gets_the_503_at_once(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=0)
    manager = stack.container.manager
    stack.fakes[LOW].gate = (asyncio.Event(), 0)
    request = post(stack, token)
    await until(lambda: manager.models[LOW].inflight == 1)
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 5)
    manager.release(high)  # type: ignore[arg-type]

    assert answer.status_code == 503
    assert answer.headers["retry-after"] == "15"
    assert "higher-priority model" in answer.text
    assert manager.models[LOW].held_now == 0
    assert manager.models[LOW].resumed == 0


async def test_a_stream_stopped_before_its_first_event_is_held_with_keep_alives(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30)
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: ANSWER
    gate = asyncio.Event()
    stack.fakes[LOW].gate = (gate, 0)  # the headers come back, the first event does not
    request = post(stack, token, stream=True)
    await until(lambda: manager.models[LOW].inflight == 1)

    high = await preempt(stack)
    await until(lambda: manager.models[LOW].held_now == 1)
    await asyncio.sleep(0.35)  # long enough for a few keep-alives
    gate.set()
    manager.release(high)  # type: ignore[arg-type]
    answer = await asyncio.wait_for(request, 15)

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/event")
    assert b": keep-alive" in answer.content  # the client was told "still here" while it waited
    assert answer.content.endswith(b"".join(ANSWER))  # then the whole answer, from its start
    assert b'"error"' not in answer.content
    assert asked(stack) == 2
    assert manager.models[LOW].resumed == 1


async def test_a_stream_stopped_after_its_first_event_ends_with_a_clear_error(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30)
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: ANSWER
    stack.fakes[LOW].gate = (asyncio.Event(), 3)  # three events come back, the rest does not
    request = post(stack, token, stream=True)
    await until(lambda: manager.models[LOW].requests == 1)  # the first event went out
    await asyncio.sleep(0.1)

    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert answer.status_code == 200
    assert b'"Hel"' in answer.content
    assert b"cannot be continued" in answer.content
    assert answer.content.rstrip().endswith(b"data: [DONE]")
    assert asked(stack) == 1
    assert manager.models[LOW].resumed == 0


async def test_a_held_request_whose_client_leaves_is_dropped_without_leaking_a_slot(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30)
    manager = stack.container.manager
    stack.fakes[LOW].gate = (asyncio.Event(), 0)
    request = post(stack, token)
    await until(lambda: manager.models[LOW].inflight == 1)
    high = await preempt(stack)
    await until(lambda: manager.models[LOW].held_now == 1)

    request.cancel()  # the client gives up
    await until(lambda: manager.models[LOW].held_now == 0 and manager.models[LOW].waiting == 0)
    manager.release(high)  # type: ignore[arg-type]
    assert manager.models[LOW].inflight == 0
    assert manager.models[LOW].resumed == 0
    assert asked(stack) == 1

    stack.fakes[LOW].gate = None  # the model still works for the next client
    again = await asyncio.wait_for(stack.chat(token, LOW), 15)
    assert again.status_code == 200


# ------------------------------------------------------------------ carry on mid-stream


async def test_a_stream_stopped_half_way_is_carried_on_when_the_admins_allow_it(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30, continue_streams=True)
    manager = stack.container.manager
    fake = stack.fakes[LOW]
    fake.stream_for = lambda body: SECOND if body.get("continue_final_message") else FIRST
    gate = asyncio.Event()
    fake.gate = (gate, 3)  # the role event and two words go out, then it stalls
    body = {"stream": True, "stream_options": {"include_usage": True}, "max_tokens": 20}
    request = post(stack, token, **body)
    await until(lambda: manager.models[LOW].requests == 1)
    await asyncio.sleep(0.2)

    high = await preempt(stack)
    await until(lambda: manager.models[LOW].held_now == 1)
    await asyncio.sleep(0.3)
    gate.set()
    manager.release(high)  # type: ignore[arg-type]
    answer = await asyncio.wait_for(request, 15)

    assert answer.status_code == 200
    assert b'"error"' not in answer.content
    assert words(answer.content) == ["Hel", "lo ", "wor", "ld"]  # one answer, no repeat
    found = [json.loads(e[6:]) for e in answer.content.split(b"\n\n") if e.startswith(b"data: {")]
    assert {e["id"] for e in found} == {"A"}  # the client never learns about the second stream
    assert b": keep-alive" in answer.content
    assert answer.content.rstrip().endswith(b"data: [DONE]")
    assert found[-1]["usage"] == {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9}
    second = [b for b in fake.seen if b.get("continue_final_message")]
    assert len(second) == 1
    assert second[0]["messages"][-1] == {
        "role": "assistant",
        "content": "Hello ",
    }
    assert second[0]["add_generation_prompt"] is False
    assert second[0]["max_tokens"] == 18
    low = manager.models[LOW]
    assert low.held_now == 0
    assert low.resumed == 1
    assert low.inflight == 0


async def test_a_stream_with_tools_is_not_carried_on_even_when_allowed(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30, continue_streams=True)
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: FIRST
    stack.fakes[LOW].gate = (asyncio.Event(), 3)
    request = post(stack, token, stream=True, tools=TOOLS)
    await until(lambda: manager.models[LOW].requests == 1)
    await asyncio.sleep(0.2)
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert b"cannot be continued" in answer.content
    assert b'"Hel"' in answer.content
    assert not any(b.get("continue_final_message") for b in stack.fakes[LOW].seen)
    assert manager.models[LOW].resumed == 0


async def test_a_carried_on_stream_that_cannot_run_again_in_time_ends_with_an_error(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=1, continue_streams=True)
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: FIRST
    stack.fakes[LOW].gate = (asyncio.Event(), 3)
    request = post(stack, token, stream=True)
    await until(lambda: manager.models[LOW].requests == 1)
    await asyncio.sleep(0.2)
    high = await preempt(stack)  # and the high one never lets go
    answer = await asyncio.wait_for(request, 15)
    manager.release(high)  # type: ignore[arg-type]

    assert b'"Hel"' in answer.content
    assert b"could not run again in time" in answer.content
    assert answer.content.rstrip().endswith(b"data: [DONE]")
    low = manager.models[LOW]
    assert low.held_now == 0
    assert low.resumed == 0
    assert low.inflight == 0


# ----------------------------------------------- held back until complete (buffer_streams)


async def stalled(
    stack: Stack, token: str, body: dict[str, object], after: int = 3
) -> tuple[asyncio.Task[httpx.Response], asyncio.Event]:
    """Send ``body``; its model sends ``after`` events and then stalls."""
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: ANSWER
    gate = asyncio.Event()
    stack.fakes[LOW].gate = (gate, after)
    request = post(stack, token, **body)
    await until(lambda: manager.models[LOW].requests == 1)  # the first bytes reached the gateway
    await asyncio.sleep(0.2)
    return request, gate


async def test_a_held_back_stream_stopped_half_way_is_run_again_for_one_clean_answer(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=True)
    manager = stack.container.manager
    request, gate = await stalled(stack, token, {"stream": True, "tools": TOOLS})
    high = await preempt(stack)
    await until(lambda: manager.models[LOW].held_now == 1)
    assert not request.done()
    await asyncio.sleep(0.3)
    gate.set()
    manager.release(high)  # type: ignore[arg-type]
    answer = await asyncio.wait_for(request, 15)

    assert answer.status_code == 200
    assert b'"error"' not in answer.content
    assert words(answer.content) == ["Hel", "lo ", "there"]  # not a word of the first try
    assert b": keep-alive" in answer.content
    assert answer.content.endswith(b"".join(ANSWER))
    assert asked(stack) == 2
    low = manager.models[LOW]
    assert low.held_now == 0
    assert low.resumed == 1
    assert low.inflight == 0


async def test_a_held_back_stream_that_is_not_stopped_is_just_the_same_answer(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=True)
    stack.fakes[LOW].stream_for = lambda _: ANSWER
    answer = await asyncio.wait_for(stack.chat(token, LOW, stream=True, tools=TOOLS), 15)

    assert answer.status_code == 200
    assert answer.content == b"".join(ANSWER)
    assert asked(stack) == 1
    assert stack.container.manager.models[LOW].resumed == 0


async def test_without_the_setting_a_stream_with_tools_still_ends_with_the_error(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=False)
    manager = stack.container.manager
    request, _ = await stalled(stack, token, {"stream": True, "tools": TOOLS})
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert b"cannot be continued" in answer.content
    assert b'"Hel"' in answer.content
    assert asked(stack) == 1


async def test_a_plain_text_stream_is_not_held_back(make_stack: StackFactory) -> None:
    """It can be carried on instead, so it is passed on as it comes (here carrying on is off)."""
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=True)
    manager = stack.container.manager
    request, _ = await stalled(stack, token, {"stream": True})
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert b'"Hel"' in answer.content
    assert b"cannot be continued" in answer.content
    assert asked(stack) == 1


async def test_a_held_back_stream_that_cannot_run_again_in_time_shows_none_of_it(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=1, buffer_streams=True)
    manager = stack.container.manager
    request, _ = await stalled(stack, token, {"stream": True, "tools": TOOLS})
    high = await preempt(stack)  # and the high one never lets go
    answer = await asyncio.wait_for(request, 15)
    manager.release(high)  # type: ignore[arg-type]

    assert b"could not run again in time" in answer.content
    assert answer.content.rstrip().endswith(b"data: [DONE]")
    assert b'"Hel"' not in answer.content  # what the first try produced was never sent
    low = manager.models[LOW]
    assert low.held_now == 0
    assert low.resumed == 0
    assert low.inflight == 0


async def test_a_held_back_stream_gives_up_after_too_many_stops(
    make_stack: StackFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxy, "_MAX_BUFFER_RETRIES", 0)
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=True)
    manager = stack.container.manager
    request, _ = await stalled(stack, token, {"stream": True, "tools": TOOLS})
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert b"again and again" in answer.content
    assert b'"Hel"' not in answer.content
    assert asked(stack) == 1
    assert manager.models[LOW].inflight == 0


async def test_an_answer_longer_than_the_limit_is_passed_on_as_it_comes(
    make_stack: StackFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxy, "_BUFFER_LIMIT", 20)
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=True)
    manager = stack.container.manager
    request, _ = await stalled(stack, token, {"stream": True, "tools": TOOLS})
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert b'"Hel"' in answer.content
    assert b"cannot be continued" in answer.content
    assert asked(stack) == 1


async def test_a_held_back_stream_whose_client_leaves_frees_its_slot(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30, buffer_streams=True)
    manager = stack.container.manager
    request, gate = await stalled(stack, token, {"stream": True, "tools": TOOLS})
    assert manager.models[LOW].inflight == 1
    request.cancel()
    await until(lambda: manager.models[LOW].inflight == 0)
    gate.set()
    again = await asyncio.wait_for(stack.chat(token, LOW, stream=True, tools=TOOLS), 15)
    assert again.status_code == 200
    assert words(again.content) == ["Hel", "lo ", "there"]


# ------------------------------------------------------------------ tokens of stopped streams


async def logged(model: str, expected: int) -> RequestLog:
    """The request row of ``model`` once it was written (the recorder works in the background)."""

    async def written() -> bool:
        return await RequestLog.filter(model=model).count() == expected

    await eventually(written)
    row = await RequestLog.filter(model=model).order_by("-id").first()
    assert row is not None
    return row


async def test_the_tokens_of_a_stream_stopped_for_good_are_still_logged(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=30)  # nothing may be carried on
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: FIRST
    stack.fakes[LOW].gate = (asyncio.Event(), 3)  # the role event and two words go out
    request = post(stack, token, stream=True, tools=TOOLS)
    await until(lambda: manager.models[LOW].requests == 1)
    await asyncio.sleep(0.2)
    high = await preempt(stack)
    answer = await asyncio.wait_for(request, 10)
    manager.release(high)  # type: ignore[arg-type]

    assert b"cannot be continued" in answer.content
    row = await logged(LOW, 1)
    assert row.status == 503
    assert row.completion_tokens == 2  # "Hel" and "lo ": the work was done, so it is counted


async def test_the_tokens_of_a_carried_on_stream_that_ends_in_an_error_are_logged(
    make_stack: StackFactory,
) -> None:
    stack, token = await rig(make_stack, resume_hold_s=1, continue_streams=True)
    manager = stack.container.manager
    stack.fakes[LOW].stream_for = lambda _: FIRST
    stack.fakes[LOW].gate = (asyncio.Event(), 3)
    request = post(stack, token, stream=True)
    await until(lambda: manager.models[LOW].requests == 1)
    await asyncio.sleep(0.2)
    high = await preempt(stack)  # and the high one never lets go
    answer = await asyncio.wait_for(request, 15)
    manager.release(high)  # type: ignore[arg-type]

    assert b"could not run again in time" in answer.content
    row = await logged(LOW, 1)
    assert row.status == 503
    assert row.completion_tokens == 2
