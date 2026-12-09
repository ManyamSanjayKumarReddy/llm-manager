"""vLLM's prefix cache: its live counters per model, and the cached tokens of each request."""

from datetime import UTC, datetime

import httpx

from llm_manager.core.models_config import ModelSpec
from llm_manager.core.usage import SseUsage, usage_from_json_tail
from llm_manager.db.models import RequestLog
from llm_manager.engine.backend import VllmBackend
from llm_manager.engine.states import State
from tests.conftest import Stack, StackFactory, eventually
from tests.fakes import USAGE

_LABELS = '{engine="0",model_name="m"}'


async def admin(stack: Stack) -> httpx.AsyncClient:
    await stack.create_user()
    return await stack.login()


# ------------------------------------------------------------ cached tokens of one answer
def test_cached_tokens_are_read_from_the_usage_of_an_answer() -> None:
    found = usage_from_json_tail(
        b'{"usage": {"prompt_tokens": 70, "completion_tokens": 5, '
        b'"prompt_tokens_details": {"cached_tokens": 64}}}'
    )
    assert found is not None
    assert (found.prompt_tokens, found.cached_tokens) == (70, 64)


def test_an_answer_that_does_not_say_has_no_cached_count() -> None:
    plain = usage_from_json_tail(b'{"usage": {"prompt_tokens": 7, "completion_tokens": 5}}')
    assert plain is not None
    assert plain.cached_tokens is None  # unknown, not zero: it must not count as a miss
    for details in (
        b"null",
        b'{"cached_tokens": null}',
        b'{"cached_tokens": "64"}',
        b'{"cached_tokens": -1}',
        b'{"cached_tokens": 71}',  # more than the whole prompt
        b'{"cached_tokens": true}',
    ):
        reply = (
            b'{"usage": {"prompt_tokens": 70, "completion_tokens": 5, '
            b'"prompt_tokens_details": ' + details + b"}}"
        )
        found = usage_from_json_tail(reply)
        assert found is not None, details
        assert found.cached_tokens is None, details


def test_cached_tokens_are_read_from_the_last_event_of_a_stream() -> None:
    sse = SseUsage(strip=False)
    sse.feed(b'data: {"choices": [{"delta": {"content": "hi"}}]}\n\n')
    sse.feed(
        b'data: {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 1, '
        b'"prompt_tokens_details": {"cached_tokens": 8}}}\n\n'
    )
    assert sse.usage is not None
    assert sse.usage.cached_tokens == 8


# ------------------------------------------------------------ vLLM's prefix cache counters
def _backend(metrics: str, status: int = 200) -> tuple[VllmBackend, ModelSpec]:
    transport = httpx.MockTransport(lambda _: httpx.Response(status, text=metrics))
    backend = VllmBackend(
        httpx.AsyncClient(transport=transport),
        sleep_level=1,
        sleep_timeout_s=1,
        wake_timeout_s=1,
    )
    return backend, ModelSpec(url="http://127.0.0.1:8025", gpus={0})


async def test_the_counters_of_vllm_0_10_are_read() -> None:
    backend, spec = _backend(
        f"vllm:gpu_prefix_cache_queries_total{_LABELS} 1000.0\n"
        f"vllm:gpu_prefix_cache_hits_total{_LABELS} 250.0\n"
        f"vllm:prompt_tokens_total{_LABELS} 1000.0\n"
    )
    assert await backend.cache_counters(spec) == (1000, 250)


async def test_the_new_names_win_and_engines_are_added_up() -> None:
    other = '{engine="1",model_name="m"}'
    backend, spec = _backend(
        f"vllm:gpu_prefix_cache_queries_total{_LABELS} 9.0\n"  # a release with both names
        f"vllm:gpu_prefix_cache_hits_total{_LABELS} 9.0\n"
        f"vllm:prefix_cache_queries_total{_LABELS} 600.0\n"
        f"vllm:prefix_cache_hits_total{_LABELS} 100.0\n"
        f"vllm:prefix_cache_queries_total{other} 400.0\n"
        f"vllm:prefix_cache_hits_total{other} 50.0\n"
        f"vllm:external_prefix_cache_queries_total{_LABELS} 7.0\n"  # LMCache's own: not these
    )
    assert await backend.cache_counters(spec) == (1000, 150)


async def test_no_counters_or_no_answer_reads_as_nothing() -> None:
    backend, spec = _backend(f"vllm:prompt_tokens_total{_LABELS} 5.0\n")
    assert await backend.cache_counters(spec) is None
    backend, spec = _backend("", status=500)
    assert await backend.cache_counters(spec) is None


async def test_the_status_shows_each_models_cache_since_its_container_started(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    stack.fakes["a"].cache_queries, stack.fakes["a"].cache_hits = 800, 200
    stack.fakes["b"].cache_names = None  # a vLLM that does not report them

    async def read() -> bool:
        return stack.container.manager.status()["a"].prefix_cache_queried_tokens == 800

    await eventually(read)
    status = stack.container.manager.status()
    assert status["a"].prefix_cache_hit_tokens == 200
    assert status["b"].prefix_cache_queried_tokens is None

    # while it is awake its counters are read again and again
    token = await stack.api_key("alpha")
    assert (await stack.chat(token, "a")).status_code == 200
    stack.fakes["a"].cache_queries, stack.fakes["a"].cache_hits = 900, 290

    async def moved() -> bool:
        return stack.container.manager.status()["a"].prefix_cache_hit_tokens == 290

    await eventually(moved)


# ------------------------------------------------------------ cache reads and writes in usage
async def test_cache_reads_and_writes_are_counted_per_key_and_model(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    token = await stack.api_key("alpha")
    stack.fakes["b"].cached_tokens = 3  # started with --enable-prompt-tokens-details
    for _ in range(2):
        assert (await stack.chat(token, "b")).status_code == 200
    assert (await stack.chat(token, "b", stream=True)).status_code == 200
    assert (await stack.chat(token, "c")).status_code == 200  # says nothing about its cache

    async def counted() -> bool:
        body = (await client.get("/api/usage?days=7")).json()
        return bool(body["totals"]["requests"] == 4)

    await eventually(counted)
    body = (await client.get("/api/usage?days=7")).json()
    assert body["totals"]["cached_tokens"] == 3 * 3
    assert body["totals"]["cache_checked_tokens"] == 3 * USAGE["prompt_tokens"]  # not model c's
    models = {m["model"]: m for m in body["models"]}
    assert (models["b"]["cached_tokens"], models["b"]["cache_checked_tokens"]) == (9, 21)
    assert (models["c"]["cached_tokens"], models["c"]["cache_checked_tokens"]) == (0, 0)
    (key,) = [k for k in body["keys"] if k["label"] == "alpha"]
    assert key["cached_tokens"] == 9
    logged = await RequestLog.filter(model="c").values_list("cached_tokens", flat=True)
    assert logged == [None]  # unknown, not zero

    overview = (await client.get("/api/overview?hours=24")).json()
    figures = {m["model"]: m for m in overview["models"]}
    assert (figures["b"]["cached_tokens"], figures["b"]["cache_checked_tokens"]) == (9, 21)
    assert figures["c"]["cache_checked_tokens"] == 0


async def test_once_a_model_reports_its_cache_a_silent_answer_counts_as_none_cached(
    make_stack: StackFactory,
) -> None:
    # vLLM leaves prompt_tokens_details out when no prompt token was cached.
    stack = await make_stack()
    token = await stack.api_key("alpha")
    fake, runtime = stack.fakes["b"], stack.container.manager.models["b"]
    assert (await stack.chat(token, "b")).status_code == 200  # nothing learned yet: unknown
    fake.cached_tokens = 4
    assert (await stack.chat(token, "b")).status_code == 200
    fake.cached_tokens = 0
    assert (await stack.chat(token, "b")).status_code == 200  # now a miss, not unknown

    async def logged() -> bool:
        return await RequestLog.filter(model="b").count() == 3

    await eventually(logged)
    rows = [r.cached_tokens for r in await RequestLog.filter(model="b").order_by("id")]
    assert rows == [None, 4, 0]

    assert runtime.reports_cached
    runtime.state = State.DOWN  # its container may come back without the flag
    assert not runtime.reports_cached


async def test_the_first_token_after_a_wake_is_set_against_the_warm_ones(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    now = datetime.now(UTC)
    rows = (  # (waited ms, model's own ttft ms, prompt tokens)
        (1500, 900, 4000),  # met the model asleep: empty prefix cache
        (1700, 1100, 4200),
        (3, 200, 3900),  # found it awake
        (0, 300, 4100),
        (0, 400, 4000),
    )
    for waited, ttft, prompt in rows:
        await RequestLog.create(
            ts=now,
            model="a",
            status=200,
            duration_ms=5000,
            queue_wait_ms=waited,
            prompt_tokens=prompt,
            completion_tokens=50,
            ttft_ms=ttft,
            gen_ms=1000,
        )
    a = (await client.get("/api/overview?hours=24")).json()["models"][0]
    assert a["timed_after_wake"] == 2
    assert (a["p50_model_ttft_after_wake_ms"], a["p50_model_ttft_warm_ms"]) == (1000, 300)
    assert (a["p50_prompt_after_wake"], a["p50_prompt_warm"]) == (4100, 4000)
    stats = (await client.get("/api/stats?hours=24")).json()
    assert stats["items"][0]["p50_model_ttft_after_wake_ms"] == 1000


async def test_the_stats_say_how_much_of_each_models_prompts_was_cached(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    now = datetime.now(UTC)
    for model, prompt, cached in (  # None: the container does not say
        ("a", 1000, 0),
        ("a", 1000, 750),
        ("a", 500, None),
        ("b", 800, None),
    ):
        await RequestLog.create(
            ts=now,
            model=model,
            status=200,
            duration_ms=100,
            queue_wait_ms=0,
            prompt_tokens=prompt,
            completion_tokens=5,
            cached_tokens=cached,
        )
    items = {m["model"]: m for m in (await client.get("/api/stats?hours=24")).json()["items"]}
    assert (items["a"]["cached_tokens"], items["a"]["cache_checked_tokens"]) == (750, 2000)
    assert items["a"]["cache_hit_rate"] == 0.375  # the request that did not say is left out
    assert items["b"]["cache_hit_rate"] is None  # unknown, not 0 %
