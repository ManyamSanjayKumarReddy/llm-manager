"""The "will it fit?" calculation, held against what really ran on an L4."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from llm_manager.core import fit
from llm_manager.core.errors import InvalidInputError
from llm_manager.core.fit import GIB, MIB, Gpu, Label, ModelFiles, Settings, Tensor, Verdict
from llm_manager.services import model_files
from llm_manager.services.model_files import ModelFilesReader

LAYOUTS = json.loads((Path(__file__).parent / "data" / "model_layouts.json").read_text())
_BYTES = {"BF16": 2, "F16": 2, "I32": 4, "U8": 1}
L4 = Gpu("NVIDIA L4", 23034 * MIB)
GPT = "openai/gpt-oss-20b"
Q7 = "Qwen/Qwen2.5-7B-Instruct-AWQ"
Q14 = "Qwen/Qwen2.5-14B-Instruct-AWQ"


def _tensor(name: str, dtype: str, shape: list[int]) -> Tensor:
    size = _BYTES[dtype]
    for side in shape:
        size *= side
    return Tensor(name, size)


def files(model: str, name: str | None = None) -> ModelFiles:
    """The real tensor list of a model; ``name`` renames it, so no measurement matches."""
    layout = LAYOUTS[model]
    tensors = [_tensor(n, *t) for n, t in layout["other"].items()]
    for layer in range(layout["config"]["num_hidden_layers"]):
        tensors += [_tensor(f"model.layers.{layer}.{n}", *t) for n, t in layout["layer"].items()]
    return ModelFiles(name or model, layout["config"], tensors)


@pytest.mark.parametrize(
    ("model", "stored", "per_token"),
    [(GPT, 12.8162, 49152), (Q7, 5.1882, 57344), (Q14, 9.2946, 196608)],
)
def test_the_files_and_the_cache_size(model: str, stored: float, per_token: int) -> None:
    found = files(model)
    assert found.weight_bytes / GIB == pytest.approx(stored, abs=0.001)
    assert fit.bytes_per_token(found.config) == per_token


@pytest.mark.parametrize(("model", "measured"), [(Q7, 10.52), (Q14, 15.77)])
def test_the_sleep_copy_of_qwen_is_calculated_closely(model: str, measured: float) -> None:
    calculated = fit.pinned_bytes(files(model).tensors) / GIB
    assert calculated <= measured
    assert calculated == pytest.approx(measured, rel=0.065)


@pytest.mark.parametrize(
    ("model", "requests", "share", "tokens"), [(GPT, 4, 0.85, 85072), (Q14, 2, 0.85, 42816)]
)
def test_a_measured_run_is_reproduced(model: str, requests: int, share: float, tokens: int) -> None:
    result = fit.estimate(files(model), L4, Settings(16384, requests, share), 70 * GIB)
    assert result.gpu is not None
    assert result.ram is not None
    assert (result.gpu.label, result.ram.label) == (Label.MEASURED, Label.MEASURED)
    assert abs(result.gpu.kv_tokens - tokens) <= 16
    assert result.verdict is Verdict.FITS


@pytest.mark.parametrize(
    ("model", "measured_ram", "measured_tokens"), [(Q14, 18.52, 42816), (Q7, 12.71, None)]
)
def test_without_its_own_measurement_the_margin_still_covers_it(
    model: str, measured_ram: float, measured_tokens: int | None
) -> None:
    unseen = files(model, "someone/else")
    result = fit.estimate(unseen, L4, Settings(16384, 2, 0.85), 70 * GIB)
    assert result.gpu is not None
    assert result.ram is not None
    assert result.ram.label is Label.CALIBRATED
    assert result.ram.expected / GIB == pytest.approx(measured_ram, rel=0.05)
    assert result.ram.high / GIB >= measured_ram  # never promises less RAM than it really took
    if measured_tokens:
        assert result.gpu.safe_kv_tokens <= measured_tokens  # nor more cache than there was


def test_unmeasured_gpt_oss_is_only_an_estimate() -> None:
    result = fit.estimate(files(GPT, "openai/gpt-oss-other"), L4, Settings(16384, 4, 0.85), None)
    assert result.ram is not None
    assert result.ram.label is Label.ESTIMATED
    assert result.ram.high / GIB >= 28.89
    assert any("not explained" in note for note in result.notes)


def test_other_settings_of_a_measured_model_keep_its_ram_but_not_its_gpu_label() -> None:
    result = fit.estimate(files(Q14), L4, Settings(8192, 2, 0.85), 40 * GIB)
    assert result.gpu is not None
    assert result.ram is not None
    assert (result.gpu.label, result.ram.label) == (Label.CALIBRATED, Label.MEASURED)


def test_too_many_requests_take_turns_and_too_long_a_context_does_not_fit() -> None:
    four = fit.estimate(files(Q14), L4, Settings(16384, 4, 0.85), 40 * GIB)
    assert four.gpu is not None
    assert not four.gpu.all_requests_fit
    assert four.gpu.full_length_requests == 2
    assert any("take turns" in note for note in four.notes)
    long = fit.estimate(files(Q14), L4, Settings(65536, 1, 0.85), 40 * GIB)
    assert long.verdict is Verdict.DOES_NOT_FIT
    assert any("above the model's own limit" in note for note in long.notes)


def test_a_context_that_only_fits_without_the_margin_is_close() -> None:
    base = fit.estimate(files(Q14), L4, Settings(16384, 1, 0.85), 40 * GIB)
    assert base.gpu is not None
    between = base.gpu.safe_kv_tokens + 16
    assert between <= base.gpu.kv_tokens
    result = fit.estimate(files(Q14), L4, Settings(between, 1, 0.85), 40 * GIB)
    assert result.gpu is not None
    assert result.gpu.verdict is Verdict.CLOSE


@pytest.mark.parametrize(
    ("available", "verdict"),
    [(33.9, Verdict.FITS), (24.0, Verdict.CLOSE), (15.6, Verdict.DOES_NOT_FIT)],
)
def test_ram_verdicts(available: float, verdict: Verdict) -> None:
    result = fit.estimate(files(Q14), L4, Settings(16384, 2, 0.85), int(available * GIB))
    assert result.ram is not None
    assert result.ram.verdict is verdict


def test_unknown_ram_is_never_called_a_fit() -> None:
    result = fit.estimate(files(Q14), L4, Settings(16384, 2, 0.85), None)
    assert result.verdict is Verdict.UNKNOWN


@pytest.mark.parametrize(
    ("share", "neighbours", "verdict"),
    [(0.85, 2, Verdict.FITS), (0.95, 2, Verdict.CLOSE), (0.98, 3, Verdict.DOES_NOT_FIT)],
)
def test_sleeping_neighbours_need_room_beside_the_share(
    share: float, neighbours: int, verdict: Verdict
) -> None:
    settings = Settings(16384, 2, share, sleeping_neighbours=neighbours)
    result = fit.estimate(files(Q14), L4, settings, 60 * GIB)
    assert result.gpu is not None
    assert result.gpu.verdict is verdict


def test_another_gpu_or_vllm_version_is_only_an_estimate() -> None:
    for gpu, settings in (
        (Gpu("NVIDIA GeForce RTX 4090", 24564 * MIB), Settings(16384, 2, 0.85)),
        (L4, Settings(16384, 2, 0.85, vllm_version="0.11.0")),
    ):
        result = fit.estimate(files(Q14), gpu, settings, 60 * GIB)
        assert result.gpu is not None
        assert result.ram is not None
        assert (result.gpu.label, result.ram.label) == (Label.ESTIMATED, Label.ESTIMATED)


def test_what_was_never_studied_is_not_guessed() -> None:
    base = files(Q14)
    for found, settings in (
        (replace(base, config={**base.config, "model_type": "mamba"}), Settings(8192, 1, 0.9)),
        (base, Settings(8192, 1, 0.9, gpu_count=2)),
        (replace(base, tensors=[]), Settings(8192, 1, 0.9)),
        (replace(base, config={"model_type": "qwen2"}), Settings(8192, 1, 0.9)),
        (replace(base, config={**base.config, "hidden_size": 1}), Settings(8192, 1, 0.9)),
        (replace(base, config={**base.config, "torch_dtype": "float32"}), Settings(8192, 1, 0.9)),
    ):
        result = fit.estimate(found, L4, settings, 60 * GIB)
        assert (result.verdict, result.gpu, result.ram) == (Verdict.UNKNOWN, None, None)
        assert result.notes


# ------------------------------------------------------------------- reading the files
def _weights(*names: str) -> bytes:
    header = {n: {"dtype": "F16", "shape": [2], "data_offsets": [0, 4]} for n in names}
    raw = json.dumps({"__metadata__": {}, **header}).encode()
    return len(raw).to_bytes(8, "little") + raw + b"\0" * 4


class Hub:
    """A pretend huggingface.co with its file host."""

    def __init__(self, *, redirect: str = "https://cdn-lfs.huggingface.co") -> None:
        self.redirect = redirect
        self.status = 200
        self.ignore_range = False
        self.seen: list[httpx.Request] = []
        self.files: dict[str, bytes] = {
            "config.json": json.dumps({"model_type": "qwen2"}).encode(),
            "a.safetensors": _weights("one", "two"),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        path = request.url.path
        if path.endswith("/tree/main"):
            return httpx.Response(200, json=[{"path": n} for n in self.files])
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".safetensors") and request.url.host == "huggingface.co":
            return httpx.Response(302, headers={"location": f"{self.redirect}/x/{name}"})
        data, wanted = self.files[name], request.headers.get("range")
        if wanted and not self.ignore_range:
            first, last = (int(x) for x in wanted.removeprefix("bytes=").split("-"))
            return httpx.Response(206, content=data[first : last + 1])
        return httpx.Response(200, content=data)


async def _read(hub: Hub, model: str = "org/name", token: str | None = None) -> ModelFiles:
    async with httpx.AsyncClient(transport=httpx.MockTransport(hub)) as http:
        return await ModelFilesReader(http).read(model, token)


async def test_only_headers_are_read_and_the_token_stays_with_hugging_face() -> None:
    hub = Hub()
    found = await _read(hub, token="hf_secret")
    assert [(t.name, t.size) for t in found.tensors] == [("one", 4), ("two", 4)]
    for request in hub.seen:
        ours = request.url.host == "huggingface.co"
        assert (request.headers.get("authorization") == "Bearer hf_secret") is ours
        if request.url.path.endswith(".safetensors"):
            assert request.headers["range"].startswith("bytes=")


async def test_the_index_decides_which_files_count() -> None:
    hub = Hub()
    hub.files["extra.safetensors"] = _weights("copy")
    hub.files["model.safetensors.index.json"] = json.dumps(
        {"weight_map": {"one": "a.safetensors"}}
    ).encode()
    assert {t.name for t in (await _read(hub)).tensors} == {"one", "two"}


@pytest.mark.parametrize(
    "model",
    ["name", "a/b/c", "../etc/passwd", "org/..", "http://169.254.169.254/x", "org/na me", ""],
)
async def test_only_a_model_id_is_accepted(model: str) -> None:
    hub = Hub()
    with pytest.raises(InvalidInputError):
        await _read(hub, model)
    assert hub.seen == []


@pytest.mark.parametrize(
    "target",
    ["https://evil.example.com", "http://cdn-lfs.huggingface.co", "https://169.254.169.254"],
)
async def test_redirects_elsewhere_are_refused(target: str) -> None:
    hub = Hub(redirect=target)
    with pytest.raises(InvalidInputError, match="redirected somewhere unexpected"):
        await _read(hub)
    assert all(r.url.host == "huggingface.co" for r in hub.seen)


@pytest.mark.parametrize(
    ("status", "message"), [(401, "token"), (404, "no such model"), (500, "HTTP 500")]
)
async def test_refusals_say_why(status: int, message: str) -> None:
    hub = Hub()
    hub.status = status
    with pytest.raises(InvalidInputError, match=message):
        await _read(hub)


async def test_a_slow_answer_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    async def stall(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    monkeypatch.setattr(model_files, "_TOTAL_S", 0.05)
    async with httpx.AsyncClient(transport=httpx.MockTransport(stall)) as http:
        with pytest.raises(InvalidInputError, match="too long"):
            await ModelFilesReader(http).read("org/name")


@pytest.mark.parametrize("drops", [1, 2, 3])
async def test_a_dropped_connection_is_tried_again(
    drops: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    hub, left = Hub(), [drops]

    def flaky(request: httpx.Request) -> httpx.Response:
        if left[0]:
            left[0] -= 1
            raise httpx.ConnectError("dropped", request=request)
        return hub(request)

    monkeypatch.setattr(model_files, "_RETRY_S", 0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(flaky)) as http:
        reading = ModelFilesReader(http).read("org/name")
        if drops < 3:
            assert len((await reading).tensors) == 2
        else:
            with pytest.raises(InvalidInputError, match="could not be reached"):
                await reading


@pytest.mark.parametrize(
    "broken",
    [
        {"ignore_range": True},
        {"data": (10**12).to_bytes(8, "little")},
        {"data": b"\x01"},
        {"data": (4).to_bytes(8, "little") + b"oops"},
    ],
)
async def test_a_file_that_cannot_be_read_safely_is_refused(broken: dict[str, Any]) -> None:
    hub = Hub()
    hub.ignore_range = broken.get("ignore_range", False)
    hub.files["a.safetensors"] = broken.get("data", hub.files["a.safetensors"])
    with pytest.raises(InvalidInputError):
        await _read(hub)
