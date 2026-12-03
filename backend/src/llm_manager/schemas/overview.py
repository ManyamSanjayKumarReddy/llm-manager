"""Schemas for the Overview page: traffic, speed and GPU time over one time range."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from llm_manager.schemas.base import ResponseSchema


class Figures(ResponseSchema):
    """Traffic, speed and GPU time added up over the range."""

    requests: int
    errors: int
    prompt_tokens: int
    completion_tokens: int
    p50_ms: float | None = Field(description="median time for a whole answer")
    p95_ms: float | None
    avg_queue_wait_ms: float | None
    timed_requests: int = Field(description="streamed requests whose speed was measured")
    p50_ttft_ms: float | None = Field(description="median time to first token, waiting included")
    p95_ttft_ms: float | None
    p50_model_ttft_ms: float | None = Field(description="the model's own part of it")
    tokens_per_s: float | None = Field(description="median output speed of one request")
    awake_s: float = Field(description="wall clock time models held their GPUs")
    busy_s: float = Field(description="... of that, with a request running")
    gpu_s: float = Field(description="awake time times the number of GPUs")
    busy_gpu_s: float


class ModelFigures(Figures):
    """The figures of one model."""

    model: str


class OverviewPoint(ResponseSchema):
    """One hour or one day of the range (empty ones are included)."""

    t: datetime  # its start, UTC
    requests: int
    errors: int
    p50_ttft_ms: float | None
    gpu_s: float
    busy_gpu_s: float


class OverviewOut(ResponseSchema):
    """Everything about the past on the Overview page."""

    hours: int
    bucket: Literal["hour", "day"]
    since: datetime
    totals: Figures
    series: list[OverviewPoint]
    models: list[ModelFigures] = Field(description="models with traffic or GPU time, busiest first")
