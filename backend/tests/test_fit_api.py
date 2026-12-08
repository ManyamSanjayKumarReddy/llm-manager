""" "Will it fit?" through the API: the calculation held against what a server is doing."""

from typing import Any

import pytest

from llm_manager.core.errors import InvalidInputError
from llm_manager.core.fit import ModelFiles
from llm_manager.engine import State
from llm_manager.services.fit import vllm_version
from tests.conftest import PORTS, Stack, StackFactory, eventually, model_state
from tests.fakes import FakeAgent
from tests.test_containers import admin, with_agent
from tests.test_fit import GPT, Q14, files

IMAGE = "mockdigilabs/vllm-openai-abortsleep-0.10.2:latest"


class Reader:
    """Hands out the real layouts instead of asking Hugging Face."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str | None]] = []

    async def read(self, model: str, token: str | None = None) -> ModelFiles:
        self.asked.append((model, token))
        if model not in (Q14, GPT):
            raise InvalidInputError("no such model or file on Hugging Face")
        return files(model)


def gpu(index: int, used: int = 0) -> dict[str, Any]:
    return {
        "index": index,
        "name": "NVIDIA L4",
        "memory_used_mb": used,
        "memory_total_mb": 23034,
        "utilization_pct": 0,
        "temperature_c": 40,
    }


async def server(
    make_stack: StackFactory, *, used: int = 0, ram_mb: int = 60000
) -> tuple[Stack, Any, FakeAgent, Reader]:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    agent.host_facts["gpus"] = [gpu(0, used), gpu(1), gpu(2, used)]
    agent.host_facts["ram_available_mb"] = ram_mb
    reader = Reader()
    stack.container.fit._reader = reader  # type: ignore[assignment]
    return stack, client, agent, reader


def asked(**changes: object) -> dict[str, object]:
    return {
        "model": Q14,
        "image": IMAGE,
        "gpus": [2],
        "max_model_len": 16384,
        "max_num_seqs": 2,
        "memory_share": 0.85,
        **changes,
    }


async def fit(client: Any, **changes: object) -> dict[str, Any]:
    response = await client.post("/api/servers/this-server/fit", json=asked(**changes))
    assert response.status_code == 200, response.text
    answer: dict[str, Any] = response.json()
    return answer


def test_the_version_comes_from_the_image_name() -> None:
    assert vllm_version(IMAGE) == "0.10.2"
    assert vllm_version("vllm/vllm-openai:v0.10.1") == "0.10.1"
    assert vllm_version("registry.example.com:5000/vllm:latest") == ""


async def test_a_measured_model_fits_an_empty_gpu(make_stack: StackFactory) -> None:
    _, client, _, _ = await server(make_stack)
    answer = await fit(client)
    assert (answer["verdict"], answer["gpu_name"]) == ("fits", "NVIDIA L4")
    assert (answer["gpu"]["label"], answer["ram"]["label"]) == ("measured", "measured")
    assert answer["gpu"]["kv_tokens"] == pytest.approx(42816, abs=16)
    assert answer["sharing"] == []
    assert answer["suggestion"] is None


async def test_little_ram_does_not_fit_whatever_the_settings(make_stack: StackFactory) -> None:
    _, client, _, _ = await server(make_stack, ram_mb=16000)
    answer = await fit(client)
    assert (answer["verdict"], answer["ram"]["verdict"]) == ("does_not_fit", "does_not_fit")
    assert answer["gpu"]["verdict"] == "fits"


async def test_a_context_too_long_comes_with_settings_that_fit(make_stack: StackFactory) -> None:
    _, client, _, _ = await server(make_stack)
    answer = await fit(client, max_model_len=32768, memory_share=0.7, max_num_seqs=1)
    assert answer["gpu"]["verdict"] == "does_not_fit"
    better = answer["suggestion"]
    again = await fit(client, max_num_seqs=1, **better)
    assert again["gpu"]["verdict"] == "fits"
    assert better["max_model_len"] == 32768  # a larger share is enough; the context stays


async def test_a_context_no_share_can_hold_is_shortened(make_stack: StackFactory) -> None:
    _, client, _, _ = await server(make_stack)
    answer = await fit(client, max_model_len=131072)
    better = answer["suggestion"]
    assert better["max_model_len"] < 131072
    assert (await fit(client, **better))["gpu"]["verdict"] == "fits"


async def test_memory_somebody_else_holds_is_noticed(make_stack: StackFactory) -> None:
    _, client, _, _ = await server(make_stack, used=12000)
    answer = await fit(client)  # GPU 2 has no registered model
    assert answer["gpu"]["verdict"] == "does_not_fit"
    assert any("already in use" in note for note in answer["notes"])


async def test_an_awake_neighbour_only_has_to_sleep_first(make_stack: StackFactory) -> None:
    stack, client, _, _ = await server(make_stack, used=20000)
    stack.fakes["b"].sleeping = False  # really awake: Wakeful checks awake models
    stack.container.manager.models["b"].state = State.AWAKE
    answer = await fit(client, gpus=[0])
    assert answer["sharing"] == ["a", "b"]
    assert answer["gpu"]["verdict"] == "fits"
    assert any("has to be asleep" in note for note in answer["notes"])


async def test_a_model_that_is_not_running_makes_the_ram_uncertain(
    make_stack: StackFactory,
) -> None:
    stack, client, _, _ = await server(make_stack)
    stack.dispatch.down.add(PORTS["c"])  # its container stopped

    async def down() -> bool:
        return model_state(stack, "c") == "down"

    await eventually(down)
    answer = await fit(client)
    assert (answer["verdict"], answer["ram"]["verdict"]) == ("close", "close")
    assert any("RAM is not counted: c" in note for note in answer["notes"])


@pytest.mark.parametrize(
    ("changes", "verdict", "words"),
    [
        ({"extra_args": "--quantization=awq"}, "unknown", "--quantization changes"),
        ({"extra_args": "--tensor_parallel_size 2"}, "unknown", "--tensor-parallel-size"),
        ({"extra_args": "--dtype float32"}, "unknown", "--dtype"),
        ({"extra_args": "--max-num-batched-tokens 32000"}, "close", "max-num-batched"),
        ({"extra_args": "--served-model-name x"}, "fits", ""),
        ({"memory_share": 0.95}, "close", "outside its share"),
        ({"memory_gb": 18}, "does_not_fit", "memory limit"),
        ({"image": "vllm/vllm-openai:latest"}, "close", "does not say which vLLM"),
        ({"model": GPT, "max_num_seqs": 4}, "close", "cuda-graph-sizes"),
    ],
)
async def test_doubt_lowers_the_answer(
    make_stack: StackFactory, changes: dict[str, object], verdict: str, words: str
) -> None:
    _, client, _, _ = await server(make_stack)
    answer = await fit(client, **changes)
    assert answer["verdict"] == verdict, answer
    assert words in " ".join(answer["notes"])


async def test_a_token_is_used_once_and_never_remembered(make_stack: StackFactory) -> None:
    _, client, _, reader = await server(make_stack)
    response = await client.post(
        "/api/servers/this-server/fit", json=asked(hf_token="hf_very_secret")
    )
    assert "hf_very_secret" not in response.text
    await fit(client)
    await fit(client)  # without a token the files are remembered
    assert reader.asked == [(Q14, "hf_very_secret"), (Q14, None)]


async def test_what_cannot_be_checked_says_why(make_stack: StackFactory) -> None:
    stack, client, _, _ = await server(make_stack)
    for path, body, status, words in (
        ("this-server", asked(gpus=[7]), 422, "has no GPU 7"),
        ("this-server", asked(model="org/none"), 422, "no such model"),
        ("gpu-box-2", asked(), 422, "agent"),
        ("nowhere", asked(), 404, "not registered"),
    ):
        response = await client.post(f"/api/servers/{path}/fit", json=body)
        assert response.status_code == status, response.text
        assert words in response.json()["detail"]
    nobody = await stack.anonymous().post("/api/servers/this-server/fit", json=asked())
    assert nobody.status_code in (401, 403)
