"""Token, request and GPU time usage, read from the stored totals."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from tortoise import Tortoise

from llm_manager.core.errors import NotFoundError
from llm_manager.db.models import ApiKey
from llm_manager.schemas.usage import (
    GpuDay,
    GpuModel,
    GpuUsage,
    UsageDay,
    UsageHour,
    UsageKey,
    UsageKeyOut,
    UsageModel,
    UsageOut,
    UsageTotals,
)

_SUMS = """
    COALESCE(SUM(u.requests), 0) AS requests,
    COALESCE(SUM(u.errors), 0) AS errors,
    COALESCE(SUM(u.prompt_tokens), 0) AS prompt_tokens,
    COALESCE(SUM(u.completion_tokens), 0) AS completion_tokens,
    COALESCE(SUM(u.cached_tokens), 0) AS cached_tokens,
    COALESCE(SUM(u.cache_checked_tokens), 0) AS cache_checked_tokens
"""
_DAILY_SQL = f"""
SELECT u.day, {_SUMS}
FROM usage_daily u
WHERE u.day >= $1 AND ($2::uuid IS NULL OR u.api_key_id = $2::uuid)
GROUP BY u.day
"""  # noqa: S608 - only a constant is inserted
_MODELS_SQL = f"""
SELECT u.model, {_SUMS}
FROM usage_daily u
WHERE u.day >= $1 AND ($2::uuid IS NULL OR u.api_key_id = $2::uuid)
GROUP BY u.model
ORDER BY SUM(u.prompt_tokens + u.completion_tokens) DESC, u.model
"""  # noqa: S608
_KEYS_SQL = f"""
SELECT k.id, k.label, k.prefix, k.revoked_at, k.last_used_at, {_SUMS}
FROM api_keys k
LEFT JOIN usage_daily u ON u.api_key_id = k.id AND u.day >= $1
WHERE ($2::uuid IS NULL OR k.id = $2::uuid)
GROUP BY k.id
ORDER BY SUM(u.prompt_tokens + u.completion_tokens) DESC NULLS LAST, k.label
"""  # noqa: S608
_GPU_DAILY_SQL = """
SELECT (hour AT TIME ZONE 'UTC')::date AS day,
       SUM(gpu_ms) AS gpu_ms, SUM(busy_gpu_ms) AS busy_gpu_ms
FROM gpu_time_hourly
WHERE hour >= $1
GROUP BY 1
"""
_GPU_MODELS_SQL = """
SELECT model, SUM(awake_ms) AS awake_ms, SUM(busy_ms) AS busy_ms,
       SUM(gpu_ms) AS gpu_ms, SUM(busy_gpu_ms) AS busy_gpu_ms
FROM gpu_time_hourly
WHERE hour >= $1
GROUP BY model
ORDER BY SUM(gpu_ms) DESC, model
"""


# The same sums, hour by hour, from the request log (which is kept for the retention period).
_LOG_SUMS = """
    COUNT(*) AS requests,
    COUNT(*) FILTER (WHERE r.status >= 400) AS errors,
    COALESCE(SUM(r.prompt_tokens), 0) AS prompt_tokens,
    COALESCE(SUM(r.completion_tokens), 0) AS completion_tokens,
    COALESCE(SUM(r.cached_tokens), 0) AS cached_tokens,
    COALESCE(SUM(r.prompt_tokens) FILTER (WHERE r.cached_tokens IS NOT NULL), 0)
        AS cache_checked_tokens
"""
_LOG_WHERE = (
    "r.ts >= $1 AND r.api_key_id IS NOT NULL AND ($2::uuid IS NULL OR r.api_key_id = $2::uuid)"
)
_HOURLY_SQL = f"""
SELECT date_trunc('hour', r.ts AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS hour, {_LOG_SUMS}
FROM request_log r
WHERE {_LOG_WHERE}
GROUP BY 1
"""  # noqa: S608 - only constants are inserted
_LOG_MODELS_SQL = f"""
SELECT r.model, {_LOG_SUMS}
FROM request_log r
WHERE {_LOG_WHERE}
GROUP BY r.model
ORDER BY SUM(r.prompt_tokens + r.completion_tokens) DESC, r.model
"""  # noqa: S608
_LOG_KEYS_SQL = f"""
SELECT k.id, k.label, k.prefix, k.revoked_at, k.last_used_at, {_LOG_SUMS}
FROM api_keys k
LEFT JOIN request_log r ON r.api_key_id = k.id AND r.ts >= $1
WHERE ($2::uuid IS NULL OR k.id = $2::uuid)
GROUP BY k.id
ORDER BY SUM(r.prompt_tokens + r.completion_tokens) DESC NULLS LAST, k.label
"""  # noqa: S608


def seconds_of(row: dict[str, Any], *names: str) -> dict[str, float]:
    """``{"gpu_s": ...}`` from the row's ``gpu_ms`` (and so on); 0 for a missing row."""
    return {f"{name}_s": int(row.get(f"{name}_ms") or 0) / 1000 for name in names}


def _numbers(row: dict[str, Any]) -> dict[str, int]:
    prompt, completion = int(row["prompt_tokens"]), int(row["completion_tokens"])
    return {
        "requests": int(row["requests"]),
        "errors": int(row["errors"]),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "cached_tokens": int(row["cached_tokens"]),
        "cache_checked_tokens": int(row["cache_checked_tokens"]),
    }


def _first_hour(hours: int) -> datetime:
    """Start of the oldest of the last ``hours`` whole UTC hours (the current hour is the last)."""
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    return now - timedelta(hours=hours - 1)


class UsageService:
    """Adds up the daily totals the recorder keeps (and the request log, for the last hours)."""

    async def _hourly(self, hours: int, key_id: UUID | None) -> list[UsageHour]:
        start = _first_hour(hours)
        rows = await Tortoise.get_connection("default").execute_query_dict(
            _HOURLY_SQL, [start, key_id]
        )
        found = {r["hour"]: _numbers(r) for r in rows}
        empty = dict.fromkeys(UsageTotals.model_fields, 0)
        return [
            UsageHour(hour=hour, **found.get(hour, empty))
            for hour in (start + timedelta(hours=i) for i in range(hours))
        ]

    @staticmethod
    async def _models_since(since: datetime, key_id: UUID | None) -> list[UsageModel]:
        rows = await Tortoise.get_connection("default").execute_query_dict(
            _LOG_MODELS_SQL, [since, key_id]
        )
        return [UsageModel(model=r["model"], **_numbers(r)) for r in rows]

    @staticmethod
    async def _keys_since(since: datetime, key_id: UUID | None) -> list[UsageKey]:
        rows = await Tortoise.get_connection("default").execute_query_dict(
            _LOG_KEYS_SQL, [since, key_id]
        )
        return [
            UsageKey(
                id=r["id"],
                label=r["label"],
                prefix=r["prefix"],
                revoked=r["revoked_at"] is not None,
                last_used_at=r["last_used_at"],
                **_numbers(r),
            )
            for r in rows
        ]

    @staticmethod
    def _start(days: int) -> date:
        """First UTC day of a window of ``days`` days that ends today."""
        return datetime.now(UTC).date() - timedelta(days=days - 1)

    async def _daily(self, days: int, key_id: UUID | None) -> list[UsageDay]:
        start = self._start(days)
        rows = await Tortoise.get_connection("default").execute_query_dict(
            _DAILY_SQL, [start, key_id]
        )
        found = {r["day"]: _numbers(r) for r in rows}
        empty = dict.fromkeys(UsageTotals.model_fields, 0)
        return [
            UsageDay(day=day, **found.get(day, empty))
            for day in (start + timedelta(days=i) for i in range(days))
        ]

    @staticmethod
    async def _models(start: date, key_id: UUID | None) -> list[UsageModel]:
        rows = await Tortoise.get_connection("default").execute_query_dict(
            _MODELS_SQL, [start, key_id]
        )
        return [UsageModel(model=r["model"], **_numbers(r)) for r in rows]

    @staticmethod
    async def _keys(start: date, key_id: UUID | None) -> list[UsageKey]:
        rows = await Tortoise.get_connection("default").execute_query_dict(
            _KEYS_SQL, [start, key_id]
        )
        return [
            UsageKey(
                id=r["id"],
                label=r["label"],
                prefix=r["prefix"],
                revoked=r["revoked_at"] is not None,
                last_used_at=r["last_used_at"],
                **_numbers(r),
            )
            for r in rows
        ]

    async def _gpu(self, days: int) -> GpuUsage:
        start = self._start(days)
        since = datetime.combine(start, time(), UTC)
        connection = Tortoise.get_connection("default")
        found = {r["day"]: r for r in await connection.execute_query_dict(_GPU_DAILY_SQL, [since])}
        daily = [
            GpuDay(day=day, **seconds_of(found.get(day, {}), "gpu", "busy_gpu"))
            for day in (start + timedelta(days=i) for i in range(days))
        ]
        models = [
            GpuModel(model=r["model"], **seconds_of(r, "awake", "busy", "gpu", "busy_gpu"))
            for r in await connection.execute_query_dict(_GPU_MODELS_SQL, [since])
        ]
        return GpuUsage(
            gpu_s=sum(d.gpu_s for d in daily),
            busy_gpu_s=sum(d.busy_gpu_s for d in daily),
            daily=daily,
            models=models,
        )

    async def overview(self, days: int, hours: int | None = None) -> UsageOut:
        """Totals, a per-day series, usage per key and model, and GPU time over ``days`` days.

        With ``hours`` it is the last N whole hours instead, hour by hour.
        """
        if hours is not None:
            hourly = await self._hourly(hours, None)
            since = _first_hour(hours)
            return UsageOut(
                days=-(-hours // 24),
                hours=hours,
                totals=UsageTotals(
                    **{f: sum(getattr(h, f) for h in hourly) for f in UsageTotals.model_fields}
                ),
                daily=[],
                hourly=hourly,
                keys=await self._keys_since(since, None),
                models=await self._models_since(since, None),
                gpu=await self._gpu(-(-hours // 24)),
            )
        daily = await self._daily(days, None)
        start = self._start(days)
        totals = UsageTotals(
            **{f: sum(getattr(d, f) for d in daily) for f in UsageTotals.model_fields}
        )
        return UsageOut(
            days=days,
            totals=totals,
            daily=daily,
            keys=await self._keys(start, None),
            models=await self._models(start, None),
            gpu=await self._gpu(days),
        )

    async def for_key(self, key_id: UUID, days: int, hours: int | None = None) -> UsageKeyOut:
        """One key's usage: a per-day series and a per-model breakdown."""
        if not await ApiKey.filter(id=key_id).exists():
            raise NotFoundError("key not found")
        if hours is not None:
            since = _first_hour(hours)
            (hour_key,) = await self._keys_since(since, key_id)
            return UsageKeyOut(
                key=hour_key,
                days=-(-hours // 24),
                hours=hours,
                daily=[],
                hourly=await self._hourly(hours, key_id),
                models=await self._models_since(since, key_id),
            )
        start = self._start(days)
        (key,) = await self._keys(start, key_id)
        return UsageKeyOut(
            key=key,
            days=days,
            daily=await self._daily(days, key_id),
            models=await self._models(start, key_id),
        )
