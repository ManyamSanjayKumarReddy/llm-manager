"""Schemas of "Verify this server" and of the list of requirements."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from llm_manager.schemas.base import ResponseSchema

Level = Literal["pass", "warn", "fail"]


class SystemOut(ResponseSchema):
    """What a server's agent says about the machine's software (``GET /system`` on the agent)."""

    os_name: str | None
    kernel: str | None
    docker_version: str | None
    docker_runtimes: list[str]
    driver_version: str | None
    cuda_version: str | None
    image_present: bool | None
    hub_reachable: bool


class CheckOut(ResponseSchema):
    """One thing that was looked at."""

    id: str = Field(description="matches a requirement's id")
    title: str
    level: Level
    detail: str = Field(description="what was found")
    fix: str | None = Field(None, description="what to do about it (warnings and failures)")


class VerifyOut(ResponseSchema):
    """The result of verifying one server."""

    server: str
    checked_at: datetime
    ok: bool = Field(description="nothing failed (warnings do not count)")
    failures: int
    warnings: int
    checks: list[CheckOut]


class RequirementOut(ResponseSchema):
    """One requirement, as the dashboard shows it."""

    id: str
    title: str
    text: str
