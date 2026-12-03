"""The Overview page's look back: one range, its totals, its points and its models."""

from datetime import UTC, datetime, timedelta

from llm_manager.db.models import GpuTimeHourly, RequestLog, Role
from llm_manager.services.overview import window
from tests.conftest import StackFactory


def test_a_day_is_cut_into_hours_and_longer_ranges_into_days() -> None:
    now = datetime(2026, 12, 3, 12, 41, 7, tzinfo=UTC)
    bucket, hours = window(24, now)
    assert (bucket, len(hours)) == ("hour", 24)
    assert hours[0] == datetime(2026, 12, 2, 13, tzinfo=UTC)
    assert hours[-1] == datetime(2026, 12, 3, 12, tzinfo=UTC)
    bucket, days = window(168, now)
    assert (bucket, len(days), days[0]) == ("day", 7, datetime(2026, 11, 27, tzinfo=UTC))
    assert len(window(720, now)[1]) == 30


async def _log(ago_h: float, model: str, status: int = 200, ttft: int | None = None) -> None:
    await RequestLog.create(
        ts=datetime.now(UTC) - timedelta(hours=ago_h),
        model=model,
        status=status,
        duration_ms=1000,
        queue_wait_ms=100,
        prompt_tokens=10,
        completion_tokens=101,
        ttft_ms=ttft,
        gen_ms=None if ttft is None else 2000,
    )


async def test_the_totals_are_the_sum_of_the_points_and_of_the_models(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    await stack.create_user("viewer1", Role.VIEWER, "a-long-passphrase")
    client = await stack.login("viewer1", "a-long-passphrase")
    await _log(0, "a", ttft=200)
    await _log(0, "a", status=500)
    await _log(3, "b", ttft=400)
    await _log(30, "a")  # before the last day
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    for at, model, gpu_ms in ((hour, "a", 60_000), (hour, "c", 30_000), (hour, "a2", 0)):
        await GpuTimeHourly.create(
            hour=at, model=model, awake_ms=gpu_ms, gpu_ms=gpu_ms, busy_gpu_ms=gpu_ms // 3
        )

    seen = (await client.get("/api/overview?hours=24")).json()
    totals = seen["totals"]
    assert (totals["requests"], totals["errors"]) == (3, 1)
    assert (totals["prompt_tokens"], totals["completion_tokens"]) == (30, 303)
    assert totals["p50_ttft_ms"] == 400  # 300 and 500, waiting included
    assert totals["p50_model_ttft_ms"] == 300
    assert totals["tokens_per_s"] == 50
    assert (totals["gpu_s"], totals["busy_gpu_s"]) == (90, 30)
    assert (seen["bucket"], len(seen["series"])) == ("hour", 24)
    assert sum(p["requests"] for p in seen["series"]) == 3
    assert sum(p["gpu_s"] for p in seen["series"]) == 90
    models = {m["model"]: m for m in seen["models"]}
    assert [m["model"] for m in seen["models"]][:2] == ["a", "b"]  # busiest first
    assert (models["a"]["requests"], models["a"]["gpu_s"]) == (2, 60)
    assert models["b"]["gpu_s"] == 0  # traffic but no GPU time on record
    assert (models["c"]["requests"], models["c"]["gpu_s"]) == (0, 30)  # held a GPU, no calls
    assert models["c"]["p50_ttft_ms"] is None

    week = (await client.get("/api/overview?hours=168")).json()
    assert (week["bucket"], len(week["series"])) == ("day", 7)
    assert week["totals"]["requests"] == 4


async def test_an_empty_range_and_who_may_look(make_stack: StackFactory) -> None:
    stack = await make_stack()
    assert (await stack.anonymous().get("/api/overview")).status_code == 401
    await stack.create_user()
    client = await stack.login()
    seen = (await client.get("/api/overview?hours=720")).json()
    assert seen["totals"]["requests"] == 0
    assert seen["totals"]["p50_ttft_ms"] is None
    assert len(seen["series"]) == 30
    assert (await client.get("/api/overview?hours=100000")).status_code == 422
