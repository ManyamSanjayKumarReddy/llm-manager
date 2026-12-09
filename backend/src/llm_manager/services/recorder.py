"""Persists request records and router events without ever slowing a request down."""

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from tortoise import Tortoise
from tortoise.exceptions import BaseORMException

from llm_manager.db.models import Event, RequestLog
from llm_manager.engine.states import GpuTime
from llm_manager.schemas.status import EventOut

log = logging.getLogger(__name__)

_QUEUE_SIZE = 10_000
_BATCH_SIZE = 200
_ERROR_STATUS = 400


@dataclass(frozen=True)
class RequestRecord:
    """One finished proxied request (no prompt or response content)."""

    model: str
    api_key_id: UUID | None
    status: int
    duration_ms: int
    queue_wait_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int | None = None  # prompt tokens found in vLLM's prefix cache (None: not said)
    ttft_ms: int | None = None  # streams only: from sending it to the model to its first output
    gen_ms: int | None = None  # streams only: from the first output to the last


@dataclass(frozen=True)
class GpuTimeRecord:
    """GPU time one model used over a short stretch (see ``GpuTime``)."""

    model: str
    used: GpuTime


_UPSERT_GPU_SQL = """
INSERT INTO gpu_time_hourly (hour, model, awake_ms, busy_ms, gpu_ms, busy_gpu_ms)
VALUES ($1, $2, $3, $4, $5, $6)
ON CONFLICT (hour, model) DO UPDATE SET
    awake_ms = gpu_time_hourly.awake_ms + EXCLUDED.awake_ms,
    busy_ms = gpu_time_hourly.busy_ms + EXCLUDED.busy_ms,
    gpu_ms = gpu_time_hourly.gpu_ms + EXCLUDED.gpu_ms,
    busy_gpu_ms = gpu_time_hourly.busy_gpu_ms + EXCLUDED.busy_gpu_ms
"""


async def _add_gpu_time(records: list[GpuTimeRecord]) -> None:
    """Add GPU time to the per-hour, per-model totals."""
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    connection = Tortoise.get_connection("default")
    for r in records:
        u = r.used
        ms = [round(seconds * 1000) for seconds in (u.awake, u.busy, u.gpu, u.busy_gpu)]
        await connection.execute_query(_UPSERT_GPU_SQL, [hour, r.model, *ms])


_UPSERT_DAILY_SQL = """
INSERT INTO usage_daily
    (day, api_key_id, model, requests, errors, prompt_tokens, completion_tokens, cached_tokens,
     cache_checked_tokens)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
ON CONFLICT (day, api_key_id, model) DO UPDATE SET
    requests = usage_daily.requests + EXCLUDED.requests,
    errors = usage_daily.errors + EXCLUDED.errors,
    prompt_tokens = usage_daily.prompt_tokens + EXCLUDED.prompt_tokens,
    completion_tokens = usage_daily.completion_tokens + EXCLUDED.completion_tokens,
    cached_tokens = usage_daily.cached_tokens + EXCLUDED.cached_tokens,
    cache_checked_tokens = usage_daily.cache_checked_tokens + EXCLUDED.cache_checked_tokens
"""


async def _add_to_daily_totals(records: list[RequestRecord]) -> None:
    """Add a batch of finished requests to the per-day, per-key, per-model totals."""
    today = datetime.now(UTC).date()
    totals: dict[tuple[UUID, str], list[int]] = {}
    for r in records:
        if r.api_key_id is None:
            continue
        row = totals.setdefault((r.api_key_id, r.model), [0, 0, 0, 0, 0, 0])
        row[0] += 1
        row[1] += int(r.status >= _ERROR_STATUS)
        row[2] += r.prompt_tokens
        row[3] += r.completion_tokens
        if r.cached_tokens is not None:  # only requests that said how much came from the cache
            row[4] += r.cached_tokens
            row[5] += r.prompt_tokens
    connection = Tortoise.get_connection("default")
    for (key_id, model), row in totals.items():
        await connection.execute_query(_UPSERT_DAILY_SQL, [today, key_id, model, *row])


_Item = RequestRecord | EventOut | GpuTimeRecord


class Recorder:
    """Queues records in memory and writes them to the database in batches.

    The queue is bounded: if the database is slow or down, records are dropped
    (and counted) rather than blocking inference.
    """

    def __init__(self) -> None:
        self._queue: asyncio.Queue[_Item] = asyncio.Queue(maxsize=_QUEUE_SIZE)
        self.dropped = 0

    def record_request(self, record: RequestRecord) -> None:
        """Queue a request record. Never blocks."""
        self._put(record)

    def record_event(self, event: EventOut) -> None:
        """Queue a router event. Never blocks."""
        self._put(event)

    def record_gpu_time(self, model: str, used: GpuTime) -> None:
        """Queue GPU time a model used. Never blocks."""
        self._put(GpuTimeRecord(model, used))

    def _put(self, item: _Item) -> None:
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            self.dropped += 1

    async def run(self) -> None:
        """Write queued records until cancelled; flush what is left on the way out."""
        try:
            while True:
                batch = [await self._queue.get()]
                while len(batch) < _BATCH_SIZE and not self._queue.empty():
                    batch.append(self._queue.get_nowait())
                await self._write(batch)
        finally:
            leftovers: list[_Item] = []
            while not self._queue.empty():
                leftovers.append(self._queue.get_nowait())
            if leftovers:
                with contextlib.suppress(asyncio.CancelledError):
                    await self._write(leftovers)

    @staticmethod
    async def _write(batch: list[_Item]) -> None:
        requests = [
            RequestLog(
                model=r.model,
                api_key_id=r.api_key_id,
                status=r.status,
                duration_ms=r.duration_ms,
                queue_wait_ms=r.queue_wait_ms,
                prompt_tokens=r.prompt_tokens,
                completion_tokens=r.completion_tokens,
                cached_tokens=r.cached_tokens,
                ttft_ms=r.ttft_ms,
                gen_ms=r.gen_ms,
            )
            for r in batch
            if isinstance(r, RequestRecord)
        ]
        events = [
            Event(ts=datetime.fromtimestamp(e.t, UTC), model=e.model, kind=e.kind, detail=e.detail)
            for e in batch
            if isinstance(e, EventOut)
        ]
        try:
            if requests:
                await RequestLog.bulk_create(requests)
                await _add_to_daily_totals([r for r in batch if isinstance(r, RequestRecord)])
            if events:
                await Event.bulk_create(events)
            await _add_gpu_time([r for r in batch if isinstance(r, GpuTimeRecord)])
        except BaseORMException:
            log.exception("could not persist %d records", len(batch))
