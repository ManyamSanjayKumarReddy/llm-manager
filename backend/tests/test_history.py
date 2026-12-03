"""Requests and events are persisted; the dashboard endpoints read them back."""

import asyncio

from llm_manager.db.models import Event, RequestLog
from tests.conftest import StackFactory, eventually, until_busy


async def test_requests_are_persisted_without_content(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    token = await stack.api_key("ci")
    for _ in range(3):
        assert (await stack.chat(token, "a")).status_code == 200

    async def written() -> bool:
        return await RequestLog.filter(model="a").count() == 3

    await eventually(written)
    row = await RequestLog.filter(model="a").first()
    assert row is not None
    assert row.status == 200
    assert await RequestLog.filter(model="a", api_key_id__isnull=False).count() == 3
    # only metadata is stored, never prompts or responses
    assert not any(n in RequestLog._meta.fields_map for n in ("body", "prompt", "response"))


async def test_events_survive_in_the_database(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    token = await stack.api_key()
    await stack.chat(token, "a")

    async def written() -> bool:
        return await Event.filter(model="a", kind="woke").exists()

    await eventually(written)


async def test_stats_endpoint_reports_per_model_history(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    token = await stack.api_key()
    await stack.chat(token, "a")
    await stack.chat(token, "a")
    await stack.chat(token, "nope")  # 404, not logged: it never reached a model

    async def written() -> bool:
        return await RequestLog.filter(model="a").count() == 2

    await eventually(written)
    client = await stack.login()
    stats = (await client.get("/api/stats?hours=1")).json()
    assert stats["total"] == 1
    (entry,) = stats["items"]
    assert entry["model"] == "a"
    assert entry["requests"] == 2
    assert entry["errors"] == 0
    assert entry["p95_ms"] is not None


def _answer(_: dict[str, object]) -> list[bytes]:
    word = b'data: {"choices": [{"delta": {"content": "w"}}]}\n\n'
    usage = b'data: {"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 11}}\n\n'
    return [word, word, usage, b"data: [DONE]\n\n"]


async def test_streamed_requests_are_timed(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    token = await stack.api_key()
    fake = stack.fakes["a"]
    fake.stream_for = _answer
    gate = asyncio.Event()
    fake.gate = (gate, 1)  # the second word comes late
    request = asyncio.ensure_future(stack.chat(token, "a", stream=True))
    await until_busy(stack, "a")
    await asyncio.sleep(0.3)
    gate.set()
    assert (await request).status_code == 200
    fake.gate = None
    await stack.chat(token, "a", stream=True, include_reasoning=False)
    await stack.chat(token, "a")  # not streamed: nothing to time

    async def written() -> bool:
        return await RequestLog.filter(model="a").count() == 3

    await eventually(written)
    timed, hidden, plain = await RequestLog.filter(model="a").order_by("id")
    assert timed.ttft_ms is not None
    assert timed.gen_ms is not None
    assert timed.gen_ms >= 200
    assert hidden.ttft_ms is not None
    assert hidden.gen_ms is None  # tokens the client never saw would inflate the speed
    assert (plain.ttft_ms, plain.gen_ms) == (None, None)


async def test_stats_report_first_token_time_and_speed(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()

    async def log(queue_wait_ms: int, tokens: int, ttft: int | None, gen: int | None) -> None:
        await RequestLog.create(
            model="a",
            status=200,
            duration_ms=2000,
            queue_wait_ms=queue_wait_ms,
            completion_tokens=tokens,
            ttft_ms=ttft,
            gen_ms=gen,
        )

    await log(0, 101, 100, 1000)  # 100 tokens after the first in one second
    await log(900, 3, 200, 1)  # too short an answer to say anything about speed
    await log(0, 50, None, None)  # not streamed
    client = await stack.login()
    (entry,) = (await client.get("/api/stats?hours=1")).json()["items"]
    assert entry["requests"] == 3
    assert entry["timed_requests"] == 2
    assert entry["p50_ttft_ms"] == 600  # halfway between 100 and 900 + 200
    assert entry["p50_model_ttft_ms"] == 150
    assert entry["tokens_per_s"] == 100


async def test_stats_without_streams_have_no_speed(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    token = await stack.api_key()
    await stack.chat(token, "a")

    async def written() -> bool:
        return await RequestLog.filter(model="a").count() == 1

    await eventually(written)
    client = await stack.login()
    (entry,) = (await client.get("/api/stats?hours=1")).json()["items"]
    assert entry["timed_requests"] == 0
    assert entry["p50_ttft_ms"] is None
    assert entry["tokens_per_s"] is None


async def test_stats_validates_the_window(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    client = await stack.login()
    assert (await client.get("/api/stats?hours=0")).status_code == 422
    assert (await client.get("/api/stats?hours=100000")).status_code == 422


async def test_status_requires_login_and_shows_models(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    assert (await stack.anonymous().get("/api/status")).status_code == 401
    client = await stack.login()
    status = (await client.get("/api/status")).json()
    assert set(status["models"]) == {"a", "b", "c"}
    assert set(status["gpus"]) == {"0", "1"}
