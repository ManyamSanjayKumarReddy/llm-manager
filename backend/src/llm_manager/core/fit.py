"""Will a model fit? GPU memory for the model on its own, server RAM for all that sleep on it.

Pure calculation: no network, no database. The method and the measurements behind the constants
are in ``docs/CAPACITY.md``. Every figure carries a label saying how far it can be trusted, and a
"fits" is only given when the model still fits with that label's safety margin. What was never
studied is reported as not supported instead of being guessed.

All sizes are bytes unless a name says otherwise; ``GIB`` is 1024**3.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

GIB = 1024**3
MIB = 1024**2

VLLM_VERSION = "0.10.2"  # everything below was measured on this version
_KV_VALUE_BYTES = 2  # a 16-bit KV cache
_KV_BLOCK_TOKENS = 16  # vLLM hands out the cache in blocks of this many tokens
_BLOCK = 2 * MIB  # PyTorch asks for GPU memory in multiples of this
_LARGE_TENSOR = MIB  # smaller tensors share blocks

RAM_SPARE = 8 * GIB  # kept free: a server without swap kills a container when RAM runs out
_SLEEPER_GPU_MEASURED = int(0.45 * GIB)  # GPU memory a sleeping model keeps, on the L4
_SLEEPER_GPU_HIGH = int(0.8 * GIB)
_SLEEPER_GPU_OTHER = int(1.4 * GIB)  # the most seen on other cards


class Label(StrEnum):
    """Where a figure comes from."""

    MEASURED = "measured"  # this model, these settings, this kind of GPU and vLLM version
    CALIBRATED = "calibrated"  # a model of the same kind was measured on this GPU
    ESTIMATED = "estimated"  # calculated only
    UNSUPPORTED = "unsupported"  # cannot be calculated


class Verdict(StrEnum):
    """The answer, from best to worst."""

    FITS = "fits"  # with the safety margin
    CLOSE = "close"  # only if nothing is bigger than expected
    UNKNOWN = "unknown"
    DOES_NOT_FIT = "does_not_fit"


_ORDER = [Verdict.FITS, Verdict.CLOSE, Verdict.UNKNOWN, Verdict.DOES_NOT_FIT]


def worst(*verdicts: Verdict) -> Verdict:
    """The least favourable of several answers."""
    return max(verdicts, key=_ORDER.index)


@dataclass(frozen=True)
class Tensor:
    """One tensor of a ``.safetensors`` file."""

    name: str
    size: int


@dataclass(frozen=True)
class ModelFiles:
    """What the files of a model say about it."""

    model: str  # the Hugging Face id
    config: Mapping[str, Any]  # config.json
    tensors: Sequence[Tensor]

    @property
    def weight_bytes(self) -> int:
        """The size of the weights as stored."""
        return sum(t.size for t in self.tensors)


@dataclass(frozen=True)
class Gpu:
    """The GPU the model would run on."""

    name: str  # as nvidia-smi prints it, such as "NVIDIA L4"
    total: int


@dataclass(frozen=True)
class Settings:
    """How the model would be started."""

    context: int
    requests: int
    memory_share: float
    gpu_count: int = 1
    sleeping_neighbours: int = 0  # other models already on the same GPU
    vllm_version: str = VLLM_VERSION


@dataclass(frozen=True)
class _Kind:
    """What was measured for one kind of model (model_type and quantization)."""

    load_factor: float  # weights on the GPU over weights in the files
    runtime: int  # GPU memory that is neither weights nor KV cache
    shared_factor: float  # shared memory while asleep over the pinned-block calculation
    shared_factor_high: float


_KINDS: dict[tuple[str, str], _Kind] = {
    # Qwen2.5 7B and 14B AWQ. The calculation was 0.9% and 6% low.
    ("qwen2", "awq"): _Kind(9.3786 / 9.2946, int(1.9 * GIB), 1.03, 1.08),
    # gpt-oss-20b. vLLM converts its weights while loading; the extra RAM is not explained yet.
    ("gpt_oss", "mxfp4"): _Kind(13.7 / 12.8162, int(1.53 * GIB), 26.73 / 15.08, 2.0),
}
# Layouts that were studied; other quantizations of them can be estimated, nothing else.
_FALLBACK: dict[str, _Kind] = {
    "qwen2": _Kind(1.0, int(1.9 * GIB), 1.03, 1.15),
    "gpt_oss": _Kind(13.7 / 12.8162, int(1.9 * GIB), 26.73 / 15.08, 2.0),
}


@dataclass(frozen=True)
class Measurement:
    """One model as it really ran."""

    model: str
    gpu: str
    context: int
    requests: int
    memory_share: float
    shared: int  # shared memory while asleep
    private: int  # the processes' own memory
    weights: int | None = None  # loaded on the GPU, from vLLM's log
    kv_tokens: int | None = None  # "GPU KV cache size", from vLLM's log
    gpu_total: int | None = None


_L4 = "NVIDIA L4"
_L4_TOTAL = 23034 * MIB


def _gib(value: float) -> int:
    return int(value * GIB)


MEASUREMENTS: tuple[Measurement, ...] = (
    Measurement(
        "openai/gpt-oss-20b", _L4, 16384, 4, 0.85, _gib(26.73), _gib(2.16),
        weights=_gib(13.7), kv_tokens=85072, gpu_total=_L4_TOTAL,
    ),
    Measurement(
        "Qwen/Qwen2.5-14B-Instruct-AWQ", _L4, 16384, 2, 0.85, _gib(15.77), _gib(2.75),
        weights=_gib(9.3786), kv_tokens=42816, gpu_total=_L4_TOTAL,
    ),
    Measurement("Qwen/Qwen2.5-7B-Instruct-AWQ", _L4, 16384, 8, 0.8, _gib(10.52), _gib(2.19)),
)  # fmt: skip

# (margin taken off the KV cache room, factor on the shared memory, private memory added)
_GPU_MARGIN = {Label.MEASURED: _gib(0.2), Label.CALIBRATED: _gib(0.5), Label.ESTIMATED: _gib(1.2)}
_PRIVATE = _gib(2.4)
_PRIVATE_HIGH = _gib(3.0)


@dataclass(frozen=True)
class GpuFit:
    """Does the model fit on the GPU while it is awake?"""

    verdict: Verdict
    label: Label
    weights: int
    runtime: int
    kv_room: int  # what is left of the memory share for the KV cache
    bytes_per_token: int
    kv_tokens: int  # expected size of the KV cache
    safe_kv_tokens: int  # with the safety margin
    all_requests_fit: bool  # every request can have the full context at the same time
    full_length_requests: int  # how many can, with the margin
    longest_context: int  # the longest context one request can safely have


@dataclass(frozen=True)
class RamFit:
    """Does the model's sleep copy fit in the server's RAM?"""

    verdict: Verdict
    label: Label
    expected: int
    high: int  # with the safety margin
    available: int | None
    left: int | None  # available RAM afterwards, if the model takes the expected amount


@dataclass(frozen=True)
class Fit:
    """The whole answer for one model."""

    verdict: Verdict
    gpu: GpuFit | None
    ram: RamFit | None
    notes: tuple[str, ...]


def kind_of(config: Mapping[str, Any]) -> tuple[str, str]:
    """(model_type, quantization), with the quantization "none" for plain weights."""
    quant = config.get("quantization_config") or {}
    return str(config.get("model_type", "")), str(quant.get("quant_method") or "none").lower()


def bytes_per_token(config: Mapping[str, Any]) -> int:
    """KV cache bytes for one token: a key and a value for every layer and KV head.

    Raises:
        KeyError: config.json does not describe the layers and heads.
    """
    heads = int(config["num_attention_heads"])
    kv_heads = int(config.get("num_key_value_heads") or heads)
    head_size = int(config.get("head_dim") or int(config["hidden_size"]) // heads)
    return 2 * int(config["num_hidden_layers"]) * kv_heads * head_size * _KV_VALUE_BYTES


def _next_power_of_two(value: int) -> int:
    return 1 << (value - 1).bit_length() if value > 0 else 0


def pinned_bytes(tensors: Sequence[Tensor]) -> int:
    """The host memory vLLM's sleep copy of these weights takes.

    Each block of weight memory is copied into pinned memory, and PyTorch rounds every pinned
    block up to a power of two. vLLM keeps q, k and v (and gate and up) as one weight each.
    """
    joined: dict[str, int] = {}
    for tensor in tensors:
        name = re.sub(r"self_attn\.(q|k|v)_proj\.", "self_attn.qkv_proj.", tensor.name)
        name = re.sub(r"mlp\.(gate|up)_proj\.", "mlp.gate_up_proj.", name)
        joined[name] = joined.get(name, 0) + tensor.size
    large = [size for size in joined.values() if size >= _LARGE_TENSOR]
    small = sum(size for size in joined.values() if size < _LARGE_TENSOR)
    blocks = [-(-size // _BLOCK) * _BLOCK for size in large]
    blocks += [_BLOCK] * -(-small // _BLOCK)
    return sum(_next_power_of_two(block) for block in blocks)


def _measurement(files: ModelFiles, gpu: Gpu, settings: Settings) -> Measurement | None:
    """What was measured for this very model on this kind of GPU and vLLM version."""
    if settings.vllm_version != VLLM_VERSION or settings.gpu_count != 1:
        return None
    wanted = files.model.lower()
    return next((m for m in MEASUREMENTS if m.model.lower() == wanted and m.gpu == gpu.name), None)


def _tokens(room: int, per_token: int) -> int:
    return max(0, room // per_token // _KV_BLOCK_TOKENS * _KV_BLOCK_TOKENS)


def _gpu_fit(files: ModelFiles, gpu: Gpu, settings: Settings, kind: _Kind, label: Label) -> GpuFit:
    per_token = bytes_per_token(files.config)
    seen = _measurement(files, gpu, settings)
    weights, runtime = int(files.weight_bytes * kind.load_factor), kind.runtime
    if seen is not None and seen.weights is not None and seen.kv_tokens is not None:
        assert seen.gpu_total is not None  # noqa: S101 - recorded together with the other two
        weights = seen.weights
        runtime = int(seen.memory_share * seen.gpu_total) - weights - seen.kv_tokens * per_token
        same = (settings.context, settings.requests, settings.memory_share) == (
            seen.context,
            seen.requests,
            seen.memory_share,
        )
        label = Label.MEASURED if same else Label.CALIBRATED
    share = int(settings.memory_share * gpu.total)
    room = share - weights - runtime
    expected = _tokens(room, per_token)
    safe = _tokens(room - _GPU_MARGIN[label], per_token)
    if safe >= settings.context:
        verdict = Verdict.FITS
    elif expected >= settings.context:
        verdict = Verdict.CLOSE
    else:
        verdict = Verdict.DOES_NOT_FIT
    # The sleeping neighbours keep a little GPU memory, outside this model's share.
    on_l4 = gpu.name == _L4
    low = settings.sleeping_neighbours * (_SLEEPER_GPU_MEASURED if on_l4 else _SLEEPER_GPU_OTHER)
    high = settings.sleeping_neighbours * (_SLEEPER_GPU_HIGH if on_l4 else _SLEEPER_GPU_OTHER)
    if share + low > gpu.total:
        verdict = Verdict.DOES_NOT_FIT
    elif share + high > gpu.total:
        verdict = worst(verdict, Verdict.CLOSE)
    longest = int(files.config.get("max_position_embeddings") or safe)
    return GpuFit(
        verdict=verdict,
        label=label,
        weights=weights,
        runtime=runtime,
        kv_room=max(0, room),
        bytes_per_token=per_token,
        kv_tokens=expected,
        safe_kv_tokens=safe,
        all_requests_fit=safe >= settings.context * settings.requests,
        full_length_requests=safe // settings.context,
        longest_context=min(safe, longest),
    )


def _ram_fit(
    files: ModelFiles,
    gpu: Gpu,
    settings: Settings,
    kind: _Kind,
    label: Label,
    available: int | None,
) -> RamFit:
    seen = _measurement(files, gpu, settings)
    if seen is not None:  # the sleep copy does not depend on context length or requests
        label = Label.MEASURED
        expected = seen.shared + seen.private
        high = int(seen.shared * 1.02) + seen.private + _gib(0.3)
    else:
        calculated = pinned_bytes(files.tensors)
        expected = int(calculated * kind.shared_factor) + _PRIVATE
        high = int(calculated * kind.shared_factor_high) + _PRIVATE_HIGH
    if available is None:
        return RamFit(Verdict.UNKNOWN, label, expected, high, None, None)
    if high <= available - RAM_SPARE:
        verdict = Verdict.FITS
    elif expected <= available - RAM_SPARE // 2:
        verdict = Verdict.CLOSE
    else:
        verdict = Verdict.DOES_NOT_FIT
    return RamFit(verdict, label, expected, high, available, available - expected)


def _unsupported(reason: str) -> Fit:
    return Fit(Verdict.UNKNOWN, None, None, (reason,))


def estimate(files: ModelFiles, gpu: Gpu, settings: Settings, ram_available: int | None) -> Fit:
    """Whether ``files`` can run on ``gpu`` with ``settings`` and sleep in ``ram_available``.

    ``ram_available`` is what the server has free now, with the models already on it loaded
    (their sleep copies stay in RAM, awake or asleep). None: unknown.
    """
    model_type, quant = kind_of(files.config)
    if settings.gpu_count != 1:
        return _unsupported("A model split over several GPUs has not been measured yet.")
    if model_type not in _FALLBACK:
        return _unsupported(f"Models of type “{model_type or 'unknown'}” are not studied yet.")
    if not files.tensors:
        return _unsupported("No .safetensors weights were found for this model.")
    if "float32" in (files.config.get("torch_dtype"), files.config.get("dtype")):
        return _unsupported("The weights are stored in 32 bits; vLLM converts them while loading.")
    try:
        per_token = bytes_per_token(files.config)
        int(files.config.get("max_position_embeddings") or 0)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        per_token = 0
    if per_token <= 0:
        return _unsupported("config.json does not describe the model's layers and attention heads.")

    notes: list[str] = []
    measured_kind = _KINDS.get((model_type, quant))
    kind = measured_kind or _FALLBACK[model_type]
    label = Label.CALIBRATED
    if measured_kind is None:
        label = Label.ESTIMATED
        notes.append(f"No model of this kind with “{quant}” weights has been measured.")
    if gpu.name != _L4:
        label = Label.ESTIMATED
        notes.append(f"Nothing has been measured this way on an {gpu.name}.")
    if settings.vllm_version != VLLM_VERSION:
        label = Label.ESTIMATED
        notes.append(f"The measurements are from vLLM {VLLM_VERSION}.")
    measured = _measurement(files, gpu, settings) is not None
    if model_type == "gpt_oss" and not measured:
        label = Label.ESTIMATED
        notes.append("Part of the sleeping RAM of gpt-oss is not explained yet.")

    gpu_fit = _gpu_fit(files, gpu, settings, kind, label)
    ram_fit = _ram_fit(files, gpu, settings, kind, label, ram_available)
    longest = files.config.get("max_position_embeddings")
    if longest and settings.context > int(longest):
        notes.append(f"The context length is above the model's own limit of {int(longest):,}.")
    if gpu_fit.verdict is not Verdict.DOES_NOT_FIT and not gpu_fit.all_requests_fit:
        notes.append("Long requests will take turns: the cache cannot hold all of them at once.")
    return Fit(worst(gpu_fit.verdict, ram_fit.verdict), gpu_fit, ram_fit, tuple(notes))


def tested_share(config: Mapping[str, Any]) -> float:
    """The highest memory share to trust: vLLM also uses GPU memory outside its share."""
    return 0.85 if kind_of(config)[0] == "gpt_oss" else 0.92


def suggest(files: ModelFiles, gpu: Gpu, settings: Settings) -> Settings | None:
    """Settings with which the model safely fits on the GPU, when the given ones do not.

    The context length is kept if any memory share allows it (the share nearest the given one);
    otherwise it is the longest that fits. None: they already fit, or nothing helps. RAM is not
    considered: the sleep copy is the same size whatever the settings.
    """
    now = estimate(files, gpu, settings, None).gpu
    if now is None or now.verdict is Verdict.FITS:
        return None
    model_type, quant = kind_of(files.config)
    kind = _KINDS.get((model_type, quant)) or _FALLBACK[model_type]

    def tried(share: float, context: int) -> GpuFit:
        changed = replace(settings, memory_share=share, context=context)
        return _gpu_fit(files, gpu, changed, kind, now.label)

    top = round(tested_share(files.config) * 100)
    shares = [percent / 100 for percent in range(50, top + 1)]
    keeping = [s for s in shares if tried(s, settings.context).verdict is Verdict.FITS]
    if keeping:
        nearest = min(keeping, key=lambda s: abs(s - settings.memory_share))
        return replace(settings, memory_share=nearest)
    shorter = []
    for share in shares:
        context = min(tried(share, settings.context).longest_context, settings.context)
        context = context // 1024 * 1024
        if context >= 2048 and tried(share, context).verdict is Verdict.FITS:
            shorter.append((context, share))
    if not shorter:
        return None
    context, share = max(shorter, key=lambda found: (found[0], -found[1]))
    return replace(settings, memory_share=share, context=context)
