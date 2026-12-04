"""Will a model fit on this server? The calculation, held against what the server is doing now.

``core/fit.py`` knows models; this adds what only the live server can tell: its GPU and free RAM
(from the agent), which models share the GPU or are not running, and start-up arguments that
change the memory a model takes. Anything doubtful lowers the answer, never raises it.
"""

import re
import time
from dataclasses import asdict, replace

from llm_manager.core import fit
from llm_manager.core.errors import InvalidInputError
from llm_manager.core.fit import GIB, MIB, Fit, Gpu, ModelFiles, Settings, Verdict, worst
from llm_manager.engine import Manager, State
from llm_manager.engine.states import HOLDS_GPU, ModelRuntime
from llm_manager.schemas.containers import HostOut
from llm_manager.schemas.fit import FitOut, FitRequest, GpuFitOut, RamFitOut, SuggestionOut
from llm_manager.services.containers import ContainerService
from llm_manager.services.model_files import ModelFilesReader

_CACHE_S = 600.0
_CACHE_SIZE = 32
_SMALL_CARD = 24 * GIB
_VERSION = re.compile(r"\d+\.\d+\.\d+")
# Start-up arguments that change what a model takes in a way that is not calculated.
_NOT_CALCULATED = frozenset(
    {
        "--quantization",
        "-q",
        "--kv-cache-dtype",
        "--load-format",
        "--revision",
        "--hf-overrides",
        "--enable-lora",
        "--speculative-config",
        "--tensor-parallel-size",
        "--pipeline-parallel-size",
        "--data-parallel-size",
        "--max-model-len",
        "--max-num-seqs",
        "--gpu-memory-utilization",
        "--num-gpu-blocks-override",
    }
)


def vllm_version(image: str) -> str:
    """The vLLM version an image's name states ("" when it states none)."""
    found = _VERSION.search(image.rsplit("/", 1)[-1])
    return found[0] if found else ""


def _arguments(extra: str) -> dict[str, str]:
    """``--name value`` and ``--name=value`` pairs, with underscores read as dashes."""
    words = extra.split()
    found: dict[str, str] = {}
    for position, word in enumerate(words):
        if word.startswith("-"):
            name, equals, value = word.partition("=")
            if not equals:
                value = words[position + 1] if position + 1 < len(words) else ""
            found[name.replace("_", "-") if name.startswith("--") else name] = value
    return found


def _lowered(
    result: Fit, note: str, *, gpu: Verdict | None = None, ram: Verdict | None = None
) -> Fit:
    """``result`` with a note, and its GPU or RAM answer made no better than the one given."""
    on_gpu, in_ram = result.gpu, result.ram
    if gpu is not None and on_gpu is not None:
        on_gpu = replace(on_gpu, verdict=worst(on_gpu.verdict, gpu))
    if ram is not None and in_ram is not None:
        in_ram = replace(in_ram, verdict=worst(in_ram.verdict, ram))
    overall = worst(result.verdict, *(v for v in (gpu, ram) if v is not None))
    return Fit(overall, on_gpu, in_ram, (*result.notes, note))


def _names(models: list[ModelRuntime]) -> str:
    return ", ".join(sorted(m.name for m in models))


class FitService:
    """Answers "will it fit?" for a server that has an agent."""

    def __init__(
        self, manager: Manager, containers: ContainerService, reader: ModelFilesReader
    ) -> None:
        self._manager = manager
        self._containers = containers
        self._reader = reader
        self._seen: dict[str, tuple[float, ModelFiles]] = {}

    async def _files(self, model: str, token: str | None) -> ModelFiles:
        """The model's files. Only what anybody may read is remembered for a while."""
        if token:
            return await self._reader.read(model, token)
        kept = self._seen.get(model)
        if kept is not None and time.monotonic() - kept[0] < _CACHE_S:
            return kept[1]
        files = await self._reader.read(model)
        self._seen.pop(model, None)
        while len(self._seen) >= _CACHE_SIZE:
            del self._seen[next(iter(self._seen))]
        self._seen[model] = (time.monotonic(), files)
        return files

    async def check(self, server: str, wanted: FitRequest) -> FitOut:
        """Whether the model fits on ``server``.

        Raises:
            NotFoundError: no such server.
            InvalidInputError: the server has no agent or no such GPU, or the model's files
                cannot be read.
        """
        host = await self._containers.host(server)
        gpus = sorted(set(wanted.gpus))
        cards = {card.index: card for card in host.gpus}
        if not cards:
            raise InvalidInputError(
                f"the agent cannot read the GPUs of {server}: {host.gpu_error or 'none found'}"
            )
        if missing := [i for i in gpus if i not in cards]:
            raise InvalidInputError(f"{server} has no GPU {missing[0]}")
        token = wanted.hf_token.get_secret_value() if wanted.hf_token else None
        files = await self._files(wanted.model, token)

        on_server = [m for m in self._manager.models.values() if m.spec.server == server]
        sharing = [m for m in on_server if m.spec.gpus & set(gpus)]
        card = Gpu(cards[gpus[0]].name, cards[gpus[0]].memory_total_mb * MIB)
        version = vllm_version(wanted.image)
        settings = Settings(
            context=wanted.max_model_len,
            requests=wanted.max_num_seqs,
            memory_share=wanted.memory_share,
            gpu_count=len(gpus),
            sleeping_neighbours=len(sharing),
            vllm_version=version,
        )
        result = fit.estimate(files, card, settings, host.ram_available_mb * MIB)
        suggestion = None
        if result.gpu is not None:
            if version != fit.VLLM_VERSION:
                found = f"holds vLLM {version}" if version else "does not say which vLLM it holds"
                result = _lowered(
                    result,
                    f"The image's name {found}; only {fit.VLLM_VERSION} has been measured.",
                    gpu=Verdict.CLOSE,
                    ram=Verdict.CLOSE,
                )
            result = self._arguments_check(result, files, card, wanted)
            result = self._server_check(result, host, card, wanted, on_server, sharing)
            better = fit.suggest(files, card, settings)
            if better is not None:
                suggestion = SuggestionOut(
                    max_model_len=better.context, memory_share=better.memory_share
                )
        return FitOut(
            verdict=result.verdict.value,
            server=server,
            gpu_name=card.name,
            gpu_total=card.total,
            sharing=sorted(m.name for m in sharing),
            weight_files=files.weight_bytes,
            gpu=GpuFitOut.model_validate(asdict(result.gpu)) if result.gpu else None,
            ram=RamFitOut.model_validate(asdict(result.ram)) if result.ram else None,
            notes=list(result.notes),
            suggestion=suggestion,
        )

    @staticmethod
    def _arguments_check(result: Fit, files: ModelFiles, card: Gpu, wanted: FitRequest) -> Fit:
        given = _arguments(wanted.extra_args)
        unknown = sorted(_NOT_CALCULATED & given.keys())
        if given.get("--dtype", "").startswith("float32") or given.get("--dtype") == "float":
            unknown.append("--dtype")
        if unknown:
            result = _lowered(
                result,
                f"{', '.join(unknown)} changes how much memory the model takes; "
                "that is not calculated.",
                gpu=Verdict.UNKNOWN,
                ram=Verdict.UNKNOWN,
            )
        if "--max-num-batched-tokens" in given:
            result = _lowered(
                result,
                "--max-num-batched-tokens changes the memory vLLM needs beside the weights.",
                gpu=Verdict.CLOSE,
            )
        gpt_oss = fit.kind_of(files.config)[0] == "gpt_oss"
        graphs = {"--cuda-graph-sizes", "--enforce-eager"} & given.keys()
        if gpt_oss and card.total <= _SMALL_CARD and not graphs:
            result = _lowered(
                result,
                "gpt-oss on a GPU of 24 GB or less ran out of memory while loading without "
                "“--cuda-graph-sizes 1 2 4 8”.",
                gpu=Verdict.CLOSE,
            )
        top = fit.tested_share(files.config)
        if wanted.memory_share > top + 0.001:
            result = _lowered(
                result,
                f"vLLM also uses GPU memory outside its share; more than {top:.0%} has not "
                "been tried for this kind of model.",
                gpu=Verdict.CLOSE,
            )
        return result

    @staticmethod
    def _server_check(
        result: Fit,
        host: HostOut,
        card: Gpu,
        wanted: FitRequest,
        on_server: list[ModelRuntime],
        sharing: list[ModelRuntime],
    ) -> Fit:
        used = max(g.memory_used_mb for g in host.gpus if g.index in wanted.gpus) * MIB
        if card.total - used < int(wanted.memory_share * card.total):
            holding = [m for m in sharing if m.state in HOLDS_GPU or m.starting]
            if holding:
                result = _lowered(
                    result,
                    f"{_names(holding)} is on the GPU now and has to be asleep before this "
                    "model is started.",
                )
            else:
                result = _lowered(
                    result,
                    f"{used / GIB:.1f} GB of the GPU is already in use, so vLLM would refuse "
                    "to start with this memory share.",
                    gpu=Verdict.DOES_NOT_FIT,
                )
        if absent := [m for m in on_server if m.state is State.DOWN]:
            result = _lowered(
                result,
                f"Not running now, so their RAM is not counted: {_names(absent)}.",
                ram=Verdict.CLOSE,
            )
        if wanted.memory_gb is not None and result.ram is not None:
            limit = wanted.memory_gb * GIB
            if limit < result.ram.high:
                result = _lowered(
                    result,
                    f"The container's memory limit of {wanted.memory_gb} GB is too low for "
                    "the sleep copy.",
                    ram=Verdict.DOES_NOT_FIT if limit < result.ram.expected else Verdict.CLOSE,
                )
        return result
