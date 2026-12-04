"""Schemas of "Will it fit?": a model and its settings against a server, before it is created."""

from typing import Annotated, Literal

from pydantic import Field

from llm_manager.schemas.base import RequestSchema, ResponseSchema
from llm_manager.schemas.containers import HfModel, Token

Answer = Literal["fits", "close", "unknown", "does_not_fit"]
Trust = Literal["measured", "calibrated", "estimated", "unsupported"]


class FitRequest(RequestSchema):
    """The model somebody wants to run, and how."""

    model: HfModel
    image: Annotated[str, Field(max_length=200)]
    gpus: Annotated[list[int], Field(min_length=1, max_length=16)]
    max_model_len: Annotated[int, Field(ge=256, le=10_000_000)]
    max_num_seqs: Annotated[int, Field(ge=1, le=100_000)]
    memory_share: Annotated[float, Field(ge=0.1, le=0.98)]
    extra_args: Annotated[str, Field(max_length=300)] = ""
    memory_gb: Annotated[int | None, Field(ge=1, le=2048)] = None
    hf_token: Token | None = Field(
        None, description="for a gated model: used for this one look at Hugging Face, not stored"
    )


class GpuFitOut(ResponseSchema):
    """The model on the GPU while it is awake. Memory figures are bytes."""

    verdict: Answer
    label: Trust
    weights: int
    runtime: int
    kv_room: int
    bytes_per_token: int
    kv_tokens: int
    safe_kv_tokens: int
    all_requests_fit: bool
    full_length_requests: int
    longest_context: int


class RamFitOut(ResponseSchema):
    """The model's copy in the server's RAM. Memory figures are bytes."""

    verdict: Answer
    label: Trust
    expected: int
    high: int
    available: int | None
    left: int | None


class SuggestionOut(ResponseSchema):
    """Settings with which the model would safely fit on the GPU."""

    max_model_len: int
    memory_share: float


class FitOut(ResponseSchema):
    """Whether the model fits, with the working."""

    verdict: Answer
    server: str
    gpu_name: str
    gpu_total: int
    sharing: list[str] = Field(description="registered models on the same GPUs")
    weight_files: int = Field(description="bytes of the model's weight files")
    gpu: GpuFitOut | None
    ram: RamFitOut | None
    notes: list[str]
    suggestion: SuggestionOut | None
