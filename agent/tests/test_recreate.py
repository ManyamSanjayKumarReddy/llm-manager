"""Reading a container's settings back, and replacing a container with changed settings."""

from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.fakes import FakeDocker, inspect_of
from tests.test_app import body
from tests.test_spec import make
from wakeful_agent.errors import SpecError
from wakeful_agent.settings import Settings
from wakeful_agent.spec import build_run, spec_from_inspect, with_changes

CASES: list[dict[str, object]] = [
    {},
    {"gpus": [0, 1], "tool_calling": True, "tool_parser": "hermes", "max_model_len": 65536},
    {"api_key": "sk-abc", "hf_token": "hf_xyz", "allow_long_context": True, "auto_restart": False},
    {"memory_gb": 32, "cpus": 8.5, "memory_share": 0.85, "max_num_seqs": 4},
    {"extra_args": "--served-model-name gpt-oss-poc --dtype auto --max-num-batched-tokens 4096"},
    {"image": "vllm/vllm-openai:v0.10.2", "tool_calling": True},
]


@pytest.mark.parametrize("changes", CASES)
def test_settings_read_back_are_the_settings_that_made_the_container(
    settings: Settings, cache_root: Path, changes: dict[str, object]
) -> None:
    spec = make(cache_root, **changes)
    command = build_run(spec, settings)
    back = spec_from_inspect(inspect_of(command))
    assert back.model_dump() == spec.model_dump()
    assert build_run(back, settings).argv == command.argv  # the same command comes out again


def test_a_container_without_wakeful_labels_cannot_be_read_back(
    settings: Settings, cache_root: Path
) -> None:
    item = inspect_of(build_run(make(cache_root), settings))
    item["Config"]["Labels"] = {}
    with pytest.raises(SpecError, match="not made with settings"):
        spec_from_inspect(item)


def test_a_flag_in_the_extra_arguments_from_before_wakeful_set_it_is_not_doubled(
    settings: Settings, cache_root: Path
) -> None:
    command = build_run(make(cache_root, extra_args="--enable-prompt-tokens-details"), settings)
    back = spec_from_inspect(inspect_of(command))
    assert back.extra_args == ""
    assert build_run(back, settings).argv.count("--enable-prompt-tokens-details") == 1


def test_changes_replace_only_what_was_sent_and_null_clears(cache_root: Path) -> None:
    spec = make(cache_root, api_key="sk-abc", memory_gb=16, max_num_seqs=4)
    changed = with_changes(spec, {"max_model_len": 4096, "memory_gb": None})
    assert (changed.max_model_len, changed.memory_gb) == (4096, None)
    assert changed.api_key == spec.api_key  # not sent: kept, never shown
    assert changed.max_num_seqs == 4
    with pytest.raises(SpecError, match="max_model_len"):
        with_changes(spec, {"max_model_len": None})  # cannot be cleared


# ------------------------------------------------------------------------ over HTTP
async def created(client: httpx.AsyncClient, cache_root: Path, **extra: object) -> None:
    response = await client.post("/containers", json=body(cache_root, **extra))
    assert response.status_code == 201, response.text


async def test_settings_are_shown_without_the_secrets(
    client: httpx.AsyncClient, cache_root: Path
) -> None:
    await created(client, cache_root, api_key="sk-secret-1", extra_args="--dtype auto")
    shown = (await client.get("/containers/qwen/settings")).json()
    assert shown["has_api_key"] is True
    assert shown["has_hf_token"] is False
    assert shown["extra_args"] == "--dtype auto"
    assert shown["port"] == 8026
    assert "sk-secret-1" not in str(shown)
    assert (await client.get("/containers/nope/settings")).status_code == 404


async def test_recreate_keeps_the_secrets_and_applies_the_changes(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root, api_key="sk-secret-1", hf_token="hf_tok")
    response = await client.post(
        "/containers/qwen/recreate",
        json={"max_model_len": 4096, "extra_args": "--dtype auto", "memory_gb": 24},
    )
    assert response.status_code == 200, response.text
    assert response.json()["name"] == "qwen"
    command = docker.runs[-1]
    assert command.env == {"VLLM_API_KEY": "sk-secret-1", "HUGGING_FACE_HUB_TOKEN": "hf_tok"}
    assert "4096" in command.argv
    assert "--dtype" in command.argv
    assert "24g" in command.argv
    assert "sk-secret-1" not in command.text
    assert list(docker.containers) == ["qwen"]  # the old one is gone, none left behind
    assert [c for c in docker.calls if c[0] in {"stop", "rename", "remove"}] == [
        ("stop", "qwen"),
        ("rename", "qwen qwen.replaced"),
        ("remove", "qwen.replaced"),
    ]
    shown = (await client.get("/containers/qwen/settings")).json()
    assert (shown["max_model_len"], shown["memory_gb"], shown["has_api_key"]) == (4096, 24, True)


async def test_a_new_key_replaces_the_old_and_null_removes_it(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root, api_key="old-key", hf_token="hf_tok")
    await client.post("/containers/qwen/recreate", json={"api_key": "new-key", "hf_token": None})
    assert docker.runs[-1].env == {"VLLM_API_KEY": "new-key"}


async def test_nothing_is_touched_when_the_new_settings_are_refused(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root)
    before = list(docker.calls)
    for changes in (
        {"extra_args": "--port 9"},  # a flag Wakeful sets itself
        {"extra_args": "--x; rm -rf /"},
        {"image": "evil/image:1"},
        {"max_model_len": None},
        {"name": "other"},  # the name, model, port and GPUs are fixed
        {"port": 9000},
        {"gpus": [1]},
        {"memory_share": 2},
    ):
        response = await client.post("/containers/qwen/recreate", json=changes)
        assert response.status_code in (422, 400), (changes, response.text)
    assert docker.calls == before
    assert len(docker.runs) == 1


async def test_a_failed_start_puts_the_old_container_back(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root)
    docker.fail_next_run = True
    response = await client.post("/containers/qwen/recreate", json={"max_model_len": 2048})
    assert response.status_code == 502
    assert list(docker.containers) == ["qwen"]  # back under its own name, nothing else
    assert docker.containers["qwen"].running  # and running again
    assert docker.runs[0] is docker.commands["qwen"]  # it is the original, not the new one


async def test_a_container_that_was_stopped_is_not_started_again_by_a_failed_attempt(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root)
    await client.post("/containers/qwen/stop")
    docker.fail_next_run = True
    await client.post("/containers/qwen/recreate", json={"max_model_len": 2048})
    assert not docker.containers["qwen"].running


async def test_a_new_image_is_downloaded_first(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root)
    await client.post("/containers/qwen/recreate", json={"image": "vllm/vllm-openai:v0.10.2"})
    assert docker.pulls == ["vllm/vllm-openai:v0.10.2"]


async def test_the_preview_shows_the_command_and_changes_nothing(
    client: httpx.AsyncClient, docker: FakeDocker, cache_root: Path
) -> None:
    await created(client, cache_root, api_key="sk-secret-1")
    calls = list(docker.calls)
    shown: Any = await client.post(
        "/containers/qwen/recreate/preview", json={"max_model_len": 2048}
    )
    command = shown.json()["command"]
    assert "--max-model-len 2048" in command
    assert "VLLM_API_KEY=********" in command
    assert "sk-secret-1" not in command
    assert docker.calls == calls
    assert len(docker.runs) == 1


async def test_containers_the_agent_did_not_create_cannot_be_recreated(
    client: httpx.AsyncClient, docker: FakeDocker
) -> None:
    for path in ("settings", "recreate", "recreate/preview"):
        method = client.get if path == "settings" else client.post
        kwargs: dict[str, Any] = {} if path == "settings" else {"json": {}}
        assert (await method(f"/containers/production-db/{path}", **kwargs)).status_code == 404
    assert docker.runs == []
