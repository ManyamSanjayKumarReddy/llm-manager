"""Dashboard schemas: live router status, history and audit trail."""

from datetime import datetime

from pydantic import Field

from llm_manager.schemas.base import ResponseSchema


class ModelStatus(ResponseSchema):
    """Live state and counters of one model (counters reset when the router restarts)."""

    server: str = Field(description="the server it runs on")
    container: str | None = Field(
        None, description="the container on that server's agent that runs it, if linked"
    )
    state: str
    detail: str | None = Field(
        None, description="why a model is starting or down, when the server's agent could tell"
    )
    priority: int
    gpus: list[int]
    inflight: int
    waiting: int
    auto_restarts: int = Field(0, description="automatic restarts of its container so far")
    held: int = Field(0, description="requests stopped for a more important model, waiting to run")
    resumed: int = Field(0, description="stopped requests that ran again afterwards")
    idle_s: float
    sleeps_after_s: float
    sleeps_in_s: float | None
    requests: int
    errors: int
    rejected: int
    wakes: int
    sleeps: int
    last_wake_s: float | None
    avg_wake_s: float | None
    waits: int
    avg_wait_s: float | None
    max_wait_s: float | None
    prefix_cache_queried_tokens: int | None = Field(
        None,
        description="prompt tokens vLLM looked up in its prefix cache since its container started "
        "(None if it does not report them)",
    )
    prefix_cache_hit_tokens: int | None = Field(
        None, description="... of those, found in the cache (cache reads); the rest were computed"
    )


class GpuHolder(ResponseSchema):
    """The model currently holding a GPU's memory."""

    model: str
    state: str


class ServerGpu(ResponseSchema):
    """One GPU of a server and who holds it."""

    gpu: int
    model: str | None
    state: str | None


class ServerStatus(ResponseSchema):
    """The GPUs (those a model is registered on) of one server, grouped for the dashboard."""

    name: str
    gpus: list[ServerGpu]


class EventOut(ResponseSchema):
    """A wake/sleep/failure event."""

    t: float = Field(description="unix timestamp")
    model: str | None
    kind: str
    detail: str


class StatusOut(ResponseSchema):
    """Everything the dashboard shows live."""

    uptime_s: int
    models: dict[str, ModelStatus]
    gpus: dict[str, GpuHolder | None]
    servers: list[ServerStatus] = Field(default_factory=list)
    events: list[EventOut]


class ModelStats(ResponseSchema):
    """Aggregates from the persistent request log."""

    model: str
    requests: int
    errors: int
    p50_ms: float | None
    p95_ms: float | None
    avg_queue_wait_ms: float | None
    timed_requests: int = Field(description="streamed requests whose speed was measured")
    p50_ttft_ms: float | None = Field(
        description="median time to first token as the client saw it, waiting and waking included"
    )
    p95_ttft_ms: float | None
    p50_model_ttft_ms: float | None = Field(
        description="median time the model itself took to the first token"
    )
    tokens_per_s: float | None = Field(description="median output speed of one request")
    timed_after_wake: int = Field(
        0, description="streamed requests that met their model asleep (with an empty prefix cache)"
    )
    p50_model_ttft_after_wake_ms: float | None = Field(
        None, description="median time the model took to the first token right after a wake"
    )
    p50_model_ttft_warm_ms: float | None = Field(
        None, description="... for requests that found it awake"
    )
    p50_prompt_after_wake: float | None = Field(
        None, description="median prompt size of the timed requests after a wake (to compare)"
    )
    p50_prompt_warm: float | None = Field(None, description="... of the warm ones")
    cached_tokens: int = Field(0, description="prompt tokens vLLM found in its prefix cache")
    cache_checked_tokens: int = Field(
        0,
        description="prompt tokens of the requests that said how many were cached (models "
        "started without --enable-prompt-tokens-details are not counted)",
    )
    cache_hit_rate: float | None = Field(
        None, description="cached_tokens / cache_checked_tokens, 0 to 1 (None: nothing checked)"
    )


class AuditOut(ResponseSchema):
    """One audit trail entry."""

    ts: datetime
    actor: str
    action: str
    target: str | None
    ip: str | None
    detail: str | None
