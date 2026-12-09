"""Schemas for token and request usage per API key and model."""

from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from llm_manager.schemas.base import ResponseSchema


class UsageTotals(ResponseSchema):
    """Requests and tokens added up over some period."""

    requests: int
    errors: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cached_tokens: int = Field(
        0, description="prompt tokens vLLM found in its prefix cache (cache reads)"
    )
    cache_checked_tokens: int = Field(
        0,
        description="prompt tokens of the requests that said how many were cached; minus "
        "cached_tokens, the ones vLLM computed and stored (cache writes). Requests to models "
        "started without --enable-prompt-tokens-details are not counted here",
    )


class UsageDay(UsageTotals):
    """One UTC day (days without traffic are included, with zeros)."""

    day: date


class UsageHour(UsageTotals):
    """One UTC hour (hours without traffic are included, with zeros)."""

    hour: datetime


class UsageModel(UsageTotals):
    """Usage of one model."""

    model: str


class UsageKey(UsageTotals):
    """Usage of one API key (keys that were not used in the period are listed with zeros)."""

    id: UUID
    label: str
    prefix: str
    revoked: bool
    last_used_at: datetime | None


class GpuUse(ResponseSchema):
    """GPU seconds: how long models held GPUs, times the number of GPUs."""

    gpu_s: float
    busy_gpu_s: float  # ... of that, with a request running


class GpuDay(GpuUse):
    """One UTC day (days without GPU time are included, with zeros)."""

    day: date


class GpuModel(GpuUse):
    """GPU time of one model."""

    model: str
    awake_s: float  # wall clock time it held its GPUs
    busy_s: float  # ... of that, with a request running


class GpuUsage(GpuUse):
    """GPU time of all models. Sleeping models hold no GPU time."""

    daily: list[GpuDay]
    models: list[GpuModel]


class UsageOut(ResponseSchema):
    """Everything on the Usage page."""

    days: int
    hours: int | None = Field(
        None,
        description="set when the page asked for the last N hours: then `hourly` is filled "
        "and `daily` is empty",
    )
    totals: UsageTotals
    daily: list[UsageDay]
    hourly: list[UsageHour] = Field(default_factory=list)
    keys: list[UsageKey]
    models: list[UsageModel]
    gpu: GpuUsage


class UsageKeyOut(ResponseSchema):
    """One API key's usage."""

    key: UsageKey
    days: int
    hours: int | None = None
    daily: list[UsageDay]
    hourly: list[UsageHour] = Field(default_factory=list)
    models: list[UsageModel]
