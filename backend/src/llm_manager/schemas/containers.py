"""Schemas for controlling containers on a server through its agent."""

import re
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, model_validator

from llm_manager.core.models_config import (
    ApiKeyText,
    IdleMinutes,
    ModelName,
    ModelUrl,
    Priority,
)
from llm_manager.schemas.base import RequestSchema, ResponseSchema

ContainerName = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")]
HfModel = Annotated[
    str,
    Field(max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)?$"),
]
Token = Annotated[SecretStr, Field(max_length=512)]
# vLLM got its "openai" tool-call parser (gpt-oss) in 0.10.2; an older image will not start with it.
_NO_OPENAI_PARSER = re.compile(r"0\.10\.[01](?!\d)")
OPENAI_PARSER_PROBLEM = (
    "vLLM 0.10.1 has no 'openai' tool-call parser (it came in 0.10.2), so the "
    "container would not start: turn tool calling off, or use a newer image"
)


def openai_parser_missing(image: str, tool_calling: bool, tool_parser: str) -> bool:
    """True when tool calling asks for the 'openai' parser on an image from before 0.10.2."""
    return _NO_OPENAI_PARSER.search(image) is not None and tool_calling and tool_parser == "openai"


class RegisterAs(RequestSchema):
    """Also register the new container as a model, so requests can reach it."""

    name: ModelName = Field(description="what clients put in the request's 'model' field")
    url: ModelUrl = Field(description="where Wakeful reaches the container")
    served_name: str | None = Field(None, max_length=200)
    idle_minutes: IdleMinutes = 10.0
    priority: Priority = 0


class ContainerCreate(RequestSchema):
    """A vLLM container to create on a server (sleep mode is always switched on)."""

    name: ContainerName
    model: HfModel
    image: Annotated[str, Field(max_length=200)]
    port: Annotated[int, Field(ge=1024, le=65535)]
    gpus: Annotated[list[int], Field(min_length=1, max_length=16)]
    cache_dir: Annotated[str, Field(max_length=300)]
    api_key: ApiKeyText | None = None
    hf_token: Token | None = None
    max_model_len: Annotated[int, Field(ge=256)] = 8192
    max_num_seqs: Annotated[int, Field(ge=1)] = 16
    memory_share: Annotated[float, Field(ge=0.1, le=0.98)] = 0.9
    allow_long_context: bool = False
    tool_calling: bool = False
    tool_parser: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,40}$")] = "openai"
    auto_restart: bool = True
    extra_args: Annotated[str, Field(max_length=300)] = ""
    memory_gb: Annotated[int | None, Field(ge=1, le=2048)] = None
    cpus: Annotated[float | None, Field(gt=0, le=512)] = None
    register_as: RegisterAs | None = None

    @model_validator(mode="after")
    def _parser_in_image(self) -> Self:
        if openai_parser_missing(self.image, self.tool_calling, self.tool_parser):
            raise ValueError(OPENAI_PARSER_PROBLEM)
        return self


class ContainerOut(ResponseSchema):
    """A container on a server, with the model registered for it (if any)."""

    name: str
    state: str
    running: bool
    status: str
    image: str
    port: int | None
    gpus: list[int]
    model: str | None = Field(description="the Hugging Face id it was started with")
    restart_policy: str
    exit_code: int | None
    oom_killed: bool
    created_at: str
    started_at: str | None
    registered_as: str | None = Field(description="the registered model that uses it")
    model_state: str | None = Field(description="that model's wake/sleep state")
    model_detail: str | None = Field(
        None, description="why that model is starting or down, when known"
    )
    command: str | None = Field(
        None, description="the docker run command it was made with (None: made before it was kept)"
    )
    waiting_for_turn: bool = Field(
        False, description="held back after the server started, so models on a GPU load in turn"
    )


class ContainerSettings(ResponseSchema):
    """What a container was created with. Its key and token are never shown, only whether set."""

    name: str
    model: str
    image: str
    port: int
    gpus: list[int]
    cache_dir: str
    has_api_key: bool
    has_hf_token: bool
    max_model_len: int
    max_num_seqs: int
    memory_share: float
    allow_long_context: bool
    tool_calling: bool
    tool_parser: str
    auto_restart: bool
    extra_args: str
    memory_gb: int | None
    cpus: float | None


class ContainerRecreate(RequestSchema):
    """New settings for a container: only the fields sent change, and null clears one.

    The name, model, port and GPUs stay as they are. An API key or token that is not sent is kept.
    """

    image: Annotated[str, Field(max_length=200)] | None = None
    api_key: ApiKeyText | None = None
    hf_token: Token | None = None
    max_model_len: Annotated[int, Field(ge=256)] | None = None
    max_num_seqs: Annotated[int, Field(ge=1)] | None = None
    memory_share: Annotated[float, Field(ge=0.1, le=0.98)] | None = None
    allow_long_context: bool | None = None
    tool_calling: bool | None = None
    tool_parser: Annotated[str, Field(pattern=r"^[a-z0-9_]{1,40}$")] | None = None
    auto_restart: bool | None = None
    extra_args: Annotated[str, Field(max_length=300)] | None = None
    memory_gb: Annotated[int, Field(ge=1, le=2048)] | None = None
    cpus: Annotated[float, Field(gt=0, le=512)] | None = None


class PreflightFinding(ResponseSchema):
    """One thing the check found."""

    level: Literal["error", "warning"]
    code: Literal["port", "name", "gpu", "memory", "holder", "agent"]
    message: str


class PreflightOut(ResponseSchema):
    """What stands in the way of creating a container with these settings."""

    checked: bool = Field(description="false: the agent is too old to look, nothing was verified")
    ok: bool = Field(description="no errors (warnings may remain)")
    suggested_port: int | None = None
    findings: list[PreflightFinding] = Field(default_factory=list)


class CommandPreview(ResponseSchema):
    """The docker run command a container with these settings would be created with."""

    command: str


class LogsOut(ResponseSchema):
    """The tail of a container's output."""

    name: str
    text: str
    truncated: bool


class GpuOut(ResponseSchema):
    """One GPU of a server."""

    index: int
    name: str
    memory_used_mb: int
    memory_total_mb: int
    utilization_pct: int
    temperature_c: int | None


class HostOut(ResponseSchema):
    """How loaded a server is."""

    gpus: list[GpuOut]
    gpu_error: str | None
    ram_total_mb: int
    ram_available_mb: int
    swap_total_mb: int
    swap_used_mb: int
    disk_total_gb: float
    disk_free_gb: float
    disk_path: str
    cpu_count: int
    load_1m: float
