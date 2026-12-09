"""The Overview page's look back: traffic, speed and GPU time over one range of time.

The range is cut into whole hours (up to a day) or whole UTC days, the current one included, so
the totals are exactly the sum of the points drawn.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from tortoise import Tortoise

from llm_manager.schemas.overview import Figures, ModelFigures, OverviewOut, OverviewPoint
from llm_manager.services.stats import SPEED_COLUMNS, after_wake
from llm_manager.services.usage import seconds_of

_REQUESTS_SQL = f"""
SELECT model, GROUPING(model) AS is_total,
       COUNT(*) AS requests,
       COUNT(*) FILTER (WHERE status >= 400) AS errors,
       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
       COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
       COALESCE(SUM(prompt_tokens) FILTER (WHERE cached_tokens IS NOT NULL), 0)
           AS cache_checked_tokens,
{SPEED_COLUMNS}
FROM request_log
WHERE ts >= $1
GROUP BY GROUPING SETS ((model), ())
"""  # noqa: S608 - the f-string only inserts a constant
_REQUEST_POINTS_SQL = """
SELECT date_trunc($2::text, ts, 'UTC') AS t,
       COUNT(*) AS requests,
       COUNT(*) FILTER (WHERE status >= 400) AS errors,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY queue_wait_ms + ttft_ms) AS p50_ttft_ms
FROM request_log
WHERE ts >= $1
GROUP BY 1
"""
_GPU_SQL = """
SELECT model, SUM(awake_ms) AS awake_ms, SUM(busy_ms) AS busy_ms,
       SUM(gpu_ms) AS gpu_ms, SUM(busy_gpu_ms) AS busy_gpu_ms
FROM gpu_time_hourly
WHERE hour >= $1
GROUP BY model
"""
_GPU_POINTS_SQL = """
SELECT date_trunc($2::text, hour, 'UTC') AS t,
       SUM(gpu_ms) AS gpu_ms, SUM(busy_gpu_ms) AS busy_gpu_ms
FROM gpu_time_hourly
WHERE hour >= $1
GROUP BY 1
"""

_COUNTS = (
    "requests",
    "errors",
    "prompt_tokens",
    "completion_tokens",
    "timed_requests",
    "cached_tokens",
    "cache_checked_tokens",
)
_SPEEDS = (
    "p50_ms",
    "p95_ms",
    "avg_queue_wait_ms",
    "p50_ttft_ms",
    "p95_ttft_ms",
    "p50_model_ttft_ms",
    "tokens_per_s",
)
_GPU_NAMES = ("awake", "busy", "gpu", "busy_gpu")


def window(hours: int, now: datetime) -> tuple[Literal["hour", "day"], list[datetime]]:
    """The bucket size and the start of every bucket of a range ending with the current one."""
    this_hour = now.replace(minute=0, second=0, microsecond=0)
    if hours <= 24:
        return "hour", [this_hour - timedelta(hours=i) for i in range(hours - 1, -1, -1)]
    today, days = this_hour.replace(hour=0), -(-hours // 24)
    return "day", [today - timedelta(days=i) for i in range(days - 1, -1, -1)]


def _round(value: float | Decimal | None) -> float | None:
    return round(float(value), 1) if value is not None else None


def _figures(requests: dict[str, Any], gpu: dict[str, Any]) -> dict[str, Any]:
    """The fields of ``Figures`` from a model's request row and GPU row (either may be empty)."""
    return {
        **{name: int(requests.get(name) or 0) for name in _COUNTS},
        **{name: _round(requests.get(name)) for name in _SPEEDS},
        **after_wake(requests),
        **seconds_of(gpu, *_GPU_NAMES),
    }


class OverviewService:
    """Adds up the request log and the GPU time for one range."""

    async def look_back(self, hours: int) -> OverviewOut:
        """Totals, a point per hour or day, and the figures of each model."""
        bucket, starts = window(hours, datetime.now(UTC))
        since = starts[0]
        query = Tortoise.get_connection("default").execute_query_dict
        rows = await query(_REQUESTS_SQL, [since])
        total = next(r for r in rows if r["is_total"])
        asked = {r["model"]: r for r in rows if not r["is_total"]}
        held = {r["model"]: r for r in await query(_GPU_SQL, [since])}
        models = [
            ModelFigures(model=name, **_figures(asked.get(name, {}), held.get(name, {})))
            for name in asked.keys() | held.keys()
        ]
        models.sort(key=lambda m: (-m.requests, -m.gpu_s, m.model))
        all_gpu = {f"{n}_ms": sum(int(r[f"{n}_ms"]) for r in held.values()) for n in _GPU_NAMES}
        asked_at = {r["t"]: r for r in await query(_REQUEST_POINTS_SQL, [since, bucket])}
        held_at = {r["t"]: r for r in await query(_GPU_POINTS_SQL, [since, bucket])}
        series = [
            OverviewPoint(
                t=start,
                requests=int(asked_at.get(start, {}).get("requests", 0)),
                errors=int(asked_at.get(start, {}).get("errors", 0)),
                p50_ttft_ms=_round(asked_at.get(start, {}).get("p50_ttft_ms")),
                **seconds_of(held_at.get(start, {}), "gpu", "busy_gpu"),
            )
            for start in starts
        ]
        return OverviewOut(
            hours=hours,
            bucket=bucket,
            since=since,
            totals=Figures(**_figures(total, all_gpu)),
            series=series,
            models=models,
        )
