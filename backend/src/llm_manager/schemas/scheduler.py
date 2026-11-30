"""Schemas for the scheduler settings admins can change."""

from datetime import datetime
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from llm_manager.core.models_config import EngineConfig
from llm_manager.schemas.base import RequestSchema, ResponseSchema

_DAY_S = 86_400.0
Seconds = Annotated[float, Field(gt=0, le=_DAY_S)]
HoldSeconds = Annotated[float, Field(ge=0, le=_DAY_S)]


class SchedulerValues(RequestSchema):
    """Every timing the scheduler uses, in seconds."""

    queue_timeout_s: Seconds = Field(description="longest a request waits for its model")
    min_awake_s: HoldSeconds = Field(description="a model's turn when another model is waiting")
    priority_hold_s: HoldSeconds = Field(description="grace for a busy higher-priority model")
    preempt_after_s: Seconds | None = Field(
        description="a request that waited this long stops a lower-priority running request; "
        "empty = never stop a running request"
    )
    resume_hold_s: HoldSeconds = Field(
        300.0,
        description="a request stopped before its answer began waits this long to be run again; "
        "0 = answer 503 at once",
    )
    continue_streams: bool = Field(
        False, description="carry on a plain-text stream stopped half way (needs a hold time)"
    )
    buffer_streams: bool = Field(
        False,
        description="send a stream that cannot be carried on only when it is complete, so a stop "
        "can be retried in full (needs a hold time)",
    )
    wake_timeout_s: Seconds = Field(description="longest one wake-up call may take")
    sleep_timeout_s: Seconds = Field(description="longest one sleep call may take")
    reaper_interval_s: Seconds = Field(description="how often idle models are checked")
    sleep_level: int = Field(ge=1, le=2, description="1 keeps weights in CPU RAM (fast wake)")
    auto_restart_max: int = Field(
        0,
        ge=0,
        le=10,
        description="restart a crashed container this many times in a row; 0 = never",
    )
    alerts_enabled: bool = Field(
        True, description="raise an alert when an agent or model stays down"
    )
    alert_after_minutes: int = Field(
        5, ge=1, le=1440, description="how long it must stay down before the alert is raised"
    )
    alert_webhook_url: str | None = Field(
        None, max_length=500, description="also POST every alert to this URL"
    )

    @model_validator(mode="after")
    def _webhook_is_a_web_address(self) -> Self:
        if self.alert_webhook_url is not None:
            parts = urlsplit(self.alert_webhook_url)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                raise ValueError("alert_webhook_url must look like https://hooks.example.com/x")
        return self

    @model_validator(mode="after")
    def _preempt_before_timeout(self) -> Self:
        if self.preempt_after_s is not None and self.preempt_after_s >= self.queue_timeout_s:
            raise ValueError("preempt_after_s must be smaller than queue_timeout_s")
        return self

    def to_engine(self) -> EngineConfig:
        """The same values as the scheduler's own config."""
        return EngineConfig(**self.model_dump())

    @classmethod
    def from_engine(cls, config: EngineConfig) -> Self:
        """The scheduler's config as settings values."""
        return cls(**config.model_dump())


class SchedulerSettingsOut(ResponseSchema):
    """What is in force now, what 'reset' restores, and who changed it last."""

    values: SchedulerValues
    defaults: SchedulerValues
    updated_at: datetime | None
    updated_by: str | None
