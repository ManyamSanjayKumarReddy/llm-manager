"""Token usage: read from what passes through, added up per day, key and model."""

import httpx
import pytest

from llm_manager.core.usage import JsonTail, SseUsage, usage_from_json_tail, wants_stream_usage
from tests.conftest import Stack, StackFactory, eventually
from tests.fakes import USAGE


async def admin(stack: Stack) -> httpx.AsyncClient:
    await stack.create_user()
    return await stack.login()


# ----------------------------------------------------------------- reading usage (pure)
def test_usage_is_read_from_the_end_of_a_json_reply() -> None:
    reply = (
        b'{"id": "x", "choices": [{"text": "hi"}], '
        b'"usage": {"prompt_tokens": 7, "completion_tokens": 5}}'
    )
    found = usage_from_json_tail(reply)
    assert found is not None
    assert (found.prompt_tokens, found.completion_tokens, found.total_tokens) == (7, 5, 12)
    assert usage_from_json_tail(b'{"choices": []}') is None
    assert usage_from_json_tail(b'{"usage": "nope"}') is None
    embeddings = usage_from_json_tail(
        b'{"data": [], "usage": {"prompt_tokens": 3, "total_tokens": 3}}'
    )
    assert embeddings is not None
    assert (embeddings.prompt_tokens, embeddings.completion_tokens) == (3, 0)


def test_only_the_tail_of_a_huge_reply_is_kept() -> None:
    tail = JsonTail()
    tail.feed(
        b'{"data": "'
        + b"x" * 1_000_000
        + b'", "usage": {"prompt_tokens": 9, "completion_tokens": 0}}'
    )
    found = tail.usage()
    assert found is not None
    assert found.prompt_tokens == 9


def test_usage_is_asked_for_on_streams_only() -> None:
    body: dict[str, object] = {"stream": True}
    assert wants_stream_usage("chat/completions", body) is False  # we asked, so hide it again
    assert body["stream_options"] == {"include_usage": True}
    keep: dict[str, object] = {"stream": True, "stream_options": {"include_usage": True}}
    assert wants_stream_usage("completions", keep) is True  # the client wants it itself
    other: dict[str, object] = {"stream": True, "stream_options": {"continuous_usage_stats": True}}
    assert wants_stream_usage("chat/completions", other) is False
    assert other["stream_options"] == {"continuous_usage_stats": True, "include_usage": True}
    plain: dict[str, object] = {}
    assert wants_stream_usage("chat/completions", plain) is None
    assert plain == {}
    assert wants_stream_usage("embeddings", {"stream": True}) is None
    assert wants_stream_usage("chat/completions", {"stream": True, "stream_options": 5}) is None


STREAM = (
    b'data: {"choices": [{"delta": {"content": "a"}}]}\n\n'
    b'data: {"choices": [], "usage": {"prompt_tokens": 4, "completion_tokens": 2}}\n\n'
    b"data: [DONE]\n\n"
)


def _run(tap: SseUsage, pieces: list[bytes]) -> bytes:
    return b"".join(tap.feed(p) for p in pieces) + tap.finish()


def test_the_usage_event_is_hidden_from_clients_that_did_not_ask() -> None:
    for size in (len(STREAM), 7, 1):  # however the network cuts the stream
        tap = SseUsage(strip=True)
        pieces = [STREAM[i : i + size] for i in range(0, len(STREAM), size)]
        sent = _run(tap, pieces)
        assert sent == (b'data: {"choices": [{"delta": {"content": "a"}}]}\n\ndata: [DONE]\n\n'), (
            size
        )
        assert tap.usage is not None
        assert (tap.usage.prompt_tokens, tap.usage.completion_tokens) == (4, 2)


def test_the_usage_event_is_kept_for_clients_that_asked() -> None:
    tap = SseUsage(strip=False)
    assert _run(tap, [STREAM[:30], STREAM[30:]]) == STREAM  # byte for byte
    assert tap.usage is not None
    assert tap.usage.completion_tokens == 2


def _text(piece: str) -> bytes:
    # with include_usage vLLM puts "usage": null on every chunk
    return b'data: {"choices": [{"delta": {"content": "%s"}}], "usage": null}\n\n' % piece.encode()


def test_a_stream_cut_before_its_usage_event_is_estimated_from_the_text_it_carried() -> None:
    tap = SseUsage(strip=True)
    tap.feed(
        b'data: {"choices": [{"delta": {"role": "assistant", "content": ""}}], "usage": null}\n\n'
    )
    for word in ("Hel", "lo ", "wor"):
        tap.feed(_text(word))
    tap.feed(b'data: {"choices": [{"text": "ld"}]}\n\n')  # a plain completion
    assert tap.usage is None
    best = tap.best()
    assert best is not None
    assert (best.prompt_tokens, best.completion_tokens) == (0, 4)  # the role event is no text


def test_the_reported_usage_wins_over_the_estimate() -> None:
    tap = SseUsage(strip=False)
    tap.feed(_text("a") + _text("b") + STREAM)
    best = tap.best()
    assert best is not None
    assert (best.prompt_tokens, best.completion_tokens) == (4, 2)


def test_a_stream_without_any_text_has_no_usage() -> None:
    tap = SseUsage(strip=False)
    tap.feed(b'data: {"choices": [{"delta": {"role": "assistant"}}]}\n\n')
    assert tap.best() is None


# ---------------------------------------------------------------------- end to end
async def test_tokens_are_counted_per_key_and_model(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    other = await stack.api_key("beta")
    for _ in range(3):
        assert (await stack.chat(token, "b")).status_code == 200
    assert (await stack.chat(token, "c")).status_code == 200
    assert (await stack.chat(other, "b")).status_code == 200

    async def counted() -> bool:
        body = (await client.get("/api/usage?days=7")).json()
        return bool(body["totals"]["requests"] == 5)

    await eventually(counted)
    body = (await client.get("/api/usage?days=7")).json()
    assert body["totals"] == {
        "requests": 5,
        "errors": 0,
        "prompt_tokens": 5 * USAGE["prompt_tokens"],
        "completion_tokens": 5 * USAGE["completion_tokens"],
        "total_tokens": 5 * USAGE["total_tokens"],
        "cached_tokens": 0,  # the fakes do not say how much was cached ...
        "cache_checked_tokens": 0,  # ... so none of it counts as a cache miss either
    }
    keys = {k["label"]: k for k in body["keys"]}
    assert keys["alpha"]["requests"] == 4
    assert keys["alpha"]["total_tokens"] == 4 * USAGE["total_tokens"]
    assert keys["beta"]["requests"] == 1
    assert body["keys"][0]["label"] == "alpha"  # biggest user first
    models = {m["model"]: m["requests"] for m in body["models"]}
    assert models == {"b": 4, "c": 1}
    assert len(body["daily"]) == 7
    assert body["daily"][-1]["requests"] == 5  # today
    assert sum(d["requests"] for d in body["daily"][:-1]) == 0


async def test_unused_keys_are_listed_with_zeros(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    await stack.api_key("quiet")
    keys = (await client.get("/api/usage")).json()["keys"]
    assert [(k["label"], k["requests"], k["total_tokens"]) for k in keys] == [("quiet", 0, 0)]


async def test_one_keys_usage(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    other = await stack.api_key("beta")
    await stack.chat(token, "b")
    await stack.chat(other, "c")

    async def both() -> bool:
        return bool((await client.get("/api/usage")).json()["totals"]["requests"] == 2)

    await eventually(both)
    keys = (await client.get("/api/usage")).json()["keys"]
    alpha = next(k for k in keys if k["label"] == "alpha")
    detail = (await client.get(f"/api/usage/keys/{alpha['id']}?days=3")).json()
    assert detail["key"]["requests"] == 1
    assert [m["model"] for m in detail["models"]] == ["b"]
    assert len(detail["daily"]) == 3
    missing = await client.get("/api/usage/keys/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404


async def test_errors_are_counted_and_cost_no_tokens(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    assert (await stack.chat(token, "b", fail=True)).status_code == 500

    async def seen() -> bool:
        return bool((await client.get("/api/usage")).json()["totals"]["requests"] == 1)

    await eventually(seen)
    totals = (await client.get("/api/usage")).json()["totals"]
    assert (totals["errors"], totals["total_tokens"]) == (1, 0)


async def test_streams_are_counted_and_the_client_sees_no_extra_event(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    plain = await stack.chat(token, "b", stream=True)
    assert "usage" not in plain.text  # we asked vLLM for it, but the client did not
    assert plain.text.rstrip().endswith("data: [DONE]")
    assert stack.fakes["b"].last_body["stream_options"] == {"include_usage": True}
    asked = await stack.chat(token, "b", stream=True, stream_options={"include_usage": True})
    assert '"usage"' in asked.text  # this client wanted it

    async def counted() -> bool:
        return bool((await client.get("/api/usage")).json()["totals"]["requests"] == 2)

    await eventually(counted)
    totals = (await client.get("/api/usage")).json()["totals"]
    assert totals["prompt_tokens"] == 2 * USAGE["prompt_tokens"]
    assert totals["completion_tokens"] == 2 * USAGE["completion_tokens"]


def test_a_stream_is_timed_from_its_first_to_its_last_generated_piece(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [100.0]
    monkeypatch.setattr("llm_manager.core.usage.time.monotonic", lambda: now[0])
    events = SseUsage(strip=True)

    def at(second: float, payload: bytes) -> None:
        now[0] = second
        events.feed(b"data: " + payload + b"\n\n")

    at(100.1, b'{"choices": [{"delta": {"role": "assistant", "content": ""}}]}')  # nothing yet
    assert events.timing(100.0) == (None, None)
    at(100.25, b'{"choices": [{"delta": {"reasoning_content": "hm"}}]}')
    at(100.5, b'{"choices": [{"delta": {"content": "hi"}}]}')
    at(100.75, b'{"choices": [{"delta": {"tool_calls": [{"index": 0}]}}]}')
    at(101.5, b'{"choices": [{"delta": {}, "finish_reason": "stop"}]}')
    at(102.0, b'{"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 3}}')
    assert events.timing(100.0) == (250, 500)


def test_a_text_completion_stream_is_timed_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("llm_manager.core.usage.time.monotonic", lambda: 10.5)
    events = SseUsage(strip=False)
    events.feed(b'data: {"choices": [{"text": "hi"}]}\n\n')
    assert events.timing(10.0) == (500, 0)


async def test_only_admins_see_usage(make_stack: StackFactory) -> None:
    stack = await make_stack()
    from llm_manager.db.models import Role

    await stack.create_user("viewer1", Role.VIEWER, "a-long-passphrase")
    viewer = await stack.login("viewer1", "a-long-passphrase")
    assert (await viewer.get("/api/usage")).status_code == 403
    assert (await stack.anonymous().get("/api/usage")).status_code == 401


async def test_the_last_hours_are_shown_hour_by_hour(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    other = await stack.api_key("beta")
    for _ in range(2):
        assert (await stack.chat(token, "b")).status_code == 200
    assert (await stack.chat(other, "c")).status_code == 200
    assert (await stack.chat(other, "c", fail=True)).status_code == 500

    async def counted() -> bool:
        return bool((await client.get("/api/usage?hours=24")).json()["totals"]["requests"] == 4)

    await eventually(counted)
    body = (await client.get("/api/usage?hours=24")).json()
    assert body["hours"] == 24
    assert body["days"] == 1
    assert body["daily"] == []
    assert len(body["hourly"]) == 24
    assert body["hourly"][-1]["requests"] == 4  # this hour
    assert sum(h["requests"] for h in body["hourly"][:-1]) == 0
    assert body["totals"]["errors"] == 1
    assert body["totals"]["prompt_tokens"] == 3 * USAGE["prompt_tokens"]  # the failure has none
    assert body["totals"]["total_tokens"] == body["hourly"][-1]["total_tokens"]
    assert {k["label"]: k["requests"] for k in body["keys"]} == {"alpha": 2, "beta": 2}
    assert {m["model"]: m["requests"] for m in body["models"]} == {"b": 2, "c": 2}
    # the day view is unchanged
    daily = (await client.get("/api/usage?days=7")).json()
    assert daily["hours"] is None
    assert daily["hourly"] == []
    assert len(daily["daily"]) == 7


async def test_one_keys_last_hours(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    other = await stack.api_key("beta")
    await stack.chat(token, "b")
    await stack.chat(other, "c")

    async def both() -> bool:
        return bool((await client.get("/api/usage?hours=6")).json()["totals"]["requests"] == 2)

    await eventually(both)
    keys = (await client.get("/api/usage?hours=6")).json()["keys"]
    alpha = next(k for k in keys if k["label"] == "alpha")
    detail = (await client.get(f"/api/usage/keys/{alpha['id']}?hours=6")).json()
    assert detail["key"]["requests"] == 1
    assert detail["hours"] == 6
    assert len(detail["hourly"]) == 6
    assert [m["model"] for m in detail["models"]] == ["b"]


async def test_the_hours_window_is_limited(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    assert (await client.get("/api/usage?hours=0")).status_code == 422
    assert (await client.get("/api/usage?hours=169")).status_code == 422
    assert (await client.get("/api/usage?hours=168")).status_code == 200
