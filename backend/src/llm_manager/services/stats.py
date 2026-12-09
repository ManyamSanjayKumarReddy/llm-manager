"""Historical statistics read from the database."""

from decimal import Decimal
from typing import Any

from tortoise import Tortoise

from llm_manager.db.models import Event
from llm_manager.schemas.status import EventOut, ModelStats

_WINDOW = "ts > now() - make_interval(hours => $1)"

# A request that waited at least this long met its model asleep (or swapped out), so it found an
# empty prefix cache: vLLM throws the cache away when it sleeps. Same as the shortest wait counted.
AFTER_WAKE_MS = 50

# How long answers took, over whatever rows are grouped (also used by the Overview page).
SPEED_COLUMNS = f"""       percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
       AVG(queue_wait_ms) AS avg_queue_wait_ms,
       COUNT(ttft_ms) AS timed_requests,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY queue_wait_ms + ttft_ms) AS p50_ttft_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY queue_wait_ms + ttft_ms) AS p95_ttft_ms,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY ttft_ms) AS p50_model_ttft_ms,
       percentile_cont(0.5) WITHIN GROUP (
           ORDER BY (completion_tokens - 1) * 1000.0 / NULLIF(gen_ms, 0)
       ) FILTER (WHERE completion_tokens >= 5 AND gen_ms > 0) AS tokens_per_s,
       COUNT(ttft_ms) FILTER (WHERE queue_wait_ms >= {AFTER_WAKE_MS}) AS timed_after_wake,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY ttft_ms)
           FILTER (WHERE queue_wait_ms >= {AFTER_WAKE_MS}) AS p50_model_ttft_after_wake_ms,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY ttft_ms)
           FILTER (WHERE queue_wait_ms < {AFTER_WAKE_MS}) AS p50_model_ttft_warm_ms,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY prompt_tokens)
           FILTER (WHERE ttft_ms IS NOT NULL AND queue_wait_ms >= {AFTER_WAKE_MS})
           AS p50_prompt_after_wake,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY prompt_tokens)
           FILTER (WHERE ttft_ms IS NOT NULL AND queue_wait_ms < {AFTER_WAKE_MS})
           AS p50_prompt_warm"""

_PER_MODEL_SQL = f"""
SELECT model,
       COUNT(*) AS requests,
       COUNT(*) FILTER (WHERE status >= 400) AS errors,
       COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
       COALESCE(SUM(prompt_tokens) FILTER (WHERE cached_tokens IS NOT NULL), 0)
           AS cache_checked_tokens,
{SPEED_COLUMNS}
FROM request_log
WHERE {_WINDOW}
GROUP BY model
ORDER BY model
LIMIT $2 OFFSET $3
"""  # noqa: S608 - the f-string only inserts a constant

_MODEL_COUNT_SQL = f"SELECT COUNT(DISTINCT model) AS n FROM request_log WHERE {_WINDOW}"  # noqa: S608


class StatsService:
    """Aggregates over the persistent request log and event history."""

    async def per_model(
        self, hours: int, *, offset: int, limit: int
    ) -> tuple[list[ModelStats], int]:
        """One page of per-model requests, errors and latency over the last ``hours``."""
        connection = Tortoise.get_connection("default")
        counted = await connection.execute_query_dict(_MODEL_COUNT_SQL, [hours])
        rows = await connection.execute_query_dict(_PER_MODEL_SQL, [hours, limit, offset])
        models = [
            ModelStats(
                model=r["model"],
                **_cache(r),
                requests=int(r["requests"]),
                errors=int(r["errors"]),
                p50_ms=_round(r["p50_ms"]),
                p95_ms=_round(r["p95_ms"]),
                avg_queue_wait_ms=_round(r["avg_queue_wait_ms"]),
                timed_requests=int(r["timed_requests"]),
                p50_ttft_ms=_round(r["p50_ttft_ms"]),
                p95_ttft_ms=_round(r["p95_ttft_ms"]),
                p50_model_ttft_ms=_round(r["p50_model_ttft_ms"]),
                tokens_per_s=_round(r["tokens_per_s"]),
                **after_wake(r),
            )
            for r in rows
        ]
        return models, int(counted[0]["n"])

    async def events_page(
        self, *, model: str | None, kind: str | None, offset: int, limit: int
    ) -> tuple[list[EventOut], int]:
        """One page of persisted events, newest first, optionally for one model or kind."""
        query = Event.all()
        if model:
            query = query.filter(model=model)
        if kind:
            query = query.filter(kind=kind)
        total = await query.count()
        rows = await query.order_by("-id").offset(offset).limit(limit)
        return [self._event(e) for e in rows], total

    @staticmethod
    def _event(e: Event) -> EventOut:
        return EventOut(t=e.ts.timestamp(), model=e.model, kind=e.kind, detail=e.detail)

    async def recent_events(self, limit: int) -> list[EventOut]:
        """The newest persisted events (survive router restarts)."""
        events = await Event.all().order_by("-id").limit(limit)
        return [self._event(e) for e in events]


def _round(value: float | Decimal | None) -> float | None:
    return round(float(value), 1) if value is not None else None


def after_wake(row: dict[str, Any]) -> dict[str, Any]:
    """The "after a wake" against "warm" fields of a row read with ``SPEED_COLUMNS``."""
    return {
        "timed_after_wake": int(row.get("timed_after_wake") or 0),
        **{
            name: _round(row.get(name))
            for name in (
                "p50_model_ttft_after_wake_ms",
                "p50_model_ttft_warm_ms",
                "p50_prompt_after_wake",
                "p50_prompt_warm",
            )
        },
    }


def _cache(row: dict[str, Any]) -> dict[str, Any]:
    """Cached prompt tokens and the share of the checked ones that were cached (None: unknown)."""
    cached, checked = int(row["cached_tokens"]), int(row["cache_checked_tokens"])
    return {
        "cached_tokens": cached,
        "cache_checked_tokens": checked,
        "cache_hit_rate": round(cached / checked, 3) if checked else None,
    }
