from pathlib import Path

import httpx
import pytest

from tests.conftest import TOKEN
from tests.fakes import FakeDocker


def body(cache_root: Path, **changes: object) -> dict[str, object]:
    return {
        "name": "qwen",
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "image": "vllm/vllm-openai:v0.10.1",
        "port": 8026,
        "gpus": [0],
        "cache_dir": str(cache_root / "hf"),
        **changes,
    }


async def test_health_needs_no_token(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz", headers={"Authorization": ""})
    assert response.status_code == 200
    assert response.json()["ok"] is True


@pytest.mark.parametrize("header", ["", "Bearer wrong", f"Basic {TOKEN}", "Bearer"])
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/containers"),
        ("GET", "/host"),
        ("GET", "/preflight"),
        ("GET", "/system"),
        ("POST", "/containers/preview"),
        ("POST", "/containers"),
        ("POST", "/containers/qwen/stop"),
        ("DELETE", "/containers/qwen"),
        ("GET", "/containers/qwen/logs"),
    ],
)
async def test_everything_else_needs_the_token(
    client: httpx.AsyncClient, method: str, path: str, header: str
) -> None:
    response = await client.request(method, path, headers={"Authorization": header})
    assert response.status_code == 401


async def test_create_list_stop_start_restart_logs_remove(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    created = await client.post("/containers", json=body(cache_root))
    assert created.status_code == 201
    assert created.json()["name"] == "qwen"
    assert created.json()["gpus"] == [0]
    assert created.json()["port"] == 8026

    assert [c["name"] for c in (await client.get("/containers")).json()] == ["qwen"]

    stopped = await client.post("/containers/qwen/stop")
    assert stopped.json()["running"] is False
    started = await client.post("/containers/qwen/start")
    assert started.json()["running"] is True
    assert (await client.post("/containers/qwen/restart")).status_code == 200

    logs = await client.get("/containers/qwen/logs", params={"tail": 50})
    assert logs.json()["text"] == "last 50 lines of qwen\n"

    assert (await client.delete("/containers/qwen")).status_code == 204
    assert (await client.get("/containers")).json() == []
    assert [c[0] for c in docker.calls] == ["stop", "start", "restart", "remove"]


async def test_containers_the_agent_did_not_create_are_invisible_and_untouchable(
    client: httpx.AsyncClient, docker: FakeDocker
) -> None:
    for method, path in [
        ("GET", "/containers/production-db"),
        ("POST", "/containers/production-db/stop"),
        ("POST", "/containers/production-db/start"),
        ("POST", "/containers/production-db/restart"),
        ("DELETE", "/containers/production-db"),
        ("GET", "/containers/production-db/logs"),
    ]:
        response = await client.request(method, path)
        assert response.status_code == 404, path
    assert docker.calls == []
    assert (await client.get("/containers")).json() == []


async def test_a_second_container_with_the_same_name_is_refused(
    client: httpx.AsyncClient, cache_root: Path
) -> None:
    assert (await client.post("/containers", json=body(cache_root))).status_code == 201
    again = await client.post("/containers", json=body(cache_root))
    assert again.status_code == 409
    assert "already exists" in again.json()["detail"]


async def test_a_name_used_by_another_container_is_reported_by_docker(
    client: httpx.AsyncClient, cache_root: Path
) -> None:
    response = await client.post("/containers", json=body(cache_root, name="production-db"))
    assert response.status_code == 502


async def test_a_missing_image_is_downloaded_first(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    docker.images.clear()
    response = await client.post("/containers", json=body(cache_root))
    assert response.status_code == 201
    assert docker.pulls == ["vllm/vllm-openai:v0.10.1"]
    assert len(docker.runs) == 1


async def test_an_image_already_there_is_not_downloaded_again(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    response = await client.post("/containers", json=body(cache_root))
    assert response.status_code == 201
    assert docker.pulls == []


async def test_a_failed_download_is_reported_and_creates_nothing(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    docker.images.clear()
    docker.unpullable.add("vllm/vllm-openai:v0.10.1")
    response = await client.post("/containers", json=body(cache_root))
    assert response.status_code == 502
    assert "docker pull failed" in response.json()["detail"]
    assert docker.runs == []


async def test_a_container_docker_could_not_start_is_cleaned_up(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    docker.run_fails_after_creating = True
    failed = await client.post("/containers", json=body(cache_root))
    assert failed.status_code == 502
    assert docker.containers == {}  # nothing half-made is left to block the next try
    docker.run_fails_after_creating = False
    assert (await client.post("/containers", json=body(cache_root))).status_code == 201


async def test_a_name_used_by_someone_else_is_never_removed(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    response = await client.post("/containers", json=body(cache_root, name="production-db"))
    assert response.status_code == 502
    assert ("remove", "production-db") not in docker.calls


async def test_a_taken_name_is_refused_before_anything_is_downloaded(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    assert (await client.post("/containers", json=body(cache_root))).status_code == 201
    docker.images.clear()
    again = await client.post("/containers", json=body(cache_root))
    assert again.status_code == 409
    assert docker.pulls == []


async def test_rule_breaking_specs_never_reach_docker(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    for changes in [
        {"image": "evil/miner:1"},
        {"cache_dir": "/etc"},
        {"extra_args": "--host 1.2.3.4"},
        {"extra_args": "; reboot"},
        {"name": "a b"},
    ]:
        response = await client.post("/containers", json=body(cache_root, **changes))
        assert response.status_code == 422, changes
        assert isinstance(response.json()["detail"], str)
    assert docker.runs == []


async def test_secrets_are_never_returned(
    client: httpx.AsyncClient, cache_root: Path, docker: FakeDocker
) -> None:
    created = await client.post(
        "/containers", json=body(cache_root, api_key="sk-very-secret", hf_token="hf_abc")
    )
    assert created.status_code == 201
    assert "sk-very-secret" not in created.text
    assert "hf_abc" not in created.text
    assert docker.runs[0].env["VLLM_API_KEY"] == "sk-very-secret"


async def test_host_figures(client: httpx.AsyncClient) -> None:
    host = (await client.get("/host")).json()
    assert host["gpus"][0]["memory_total_mb"] == 16311
    assert host["ram_available_mb"] == 20000


async def test_log_tail_is_bounded(client: httpx.AsyncClient, cache_root: Path) -> None:
    await client.post("/containers", json=body(cache_root))
    assert (await client.get("/containers/qwen/logs", params={"tail": 0})).status_code == 422
    assert (await client.get("/containers/qwen/logs", params={"tail": 99999})).status_code == 422


async def test_preflight_lists_ports_and_every_container(client: httpx.AsyncClient) -> None:
    data = (await client.get("/preflight")).json()
    assert 8025 in data["listening_ports"]
    names = {c["name"]: c for c in data["containers"]}
    assert names["other-vllm"]["ports"] == [8025]
    assert names["other-vllm"]["managed"] is False


async def test_preview_shows_the_command_without_creating_anything(
    client: httpx.AsyncClient, cache_root: Path
) -> None:
    spec = {
        "name": "qwen",
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "image": "vllm/vllm-openai:v0.10.1",
        "port": 8026,
        "gpus": [0],
        "cache_dir": str(cache_root / "hf"),
        "api_key": "sk-secret",
    }
    shown = (await client.post("/containers/preview", json=spec)).json()["command"]
    assert shown.startswith("docker run -d")
    assert "VLLM_API_KEY=********" in shown
    assert "sk-secret" not in shown
    assert (await client.get("/containers")).json() == []
    bad = await client.post("/containers/preview", json={**spec, "image": "evil/image:1"})
    assert bad.status_code == 422
    assert "allowed" in bad.json()["detail"]


async def test_a_created_container_reports_the_command_it_was_made_with(
    client: httpx.AsyncClient, cache_root: Path
) -> None:
    spec = {
        "name": "qwen",
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "image": "vllm/vllm-openai:v0.10.1",
        "port": 8026,
        "gpus": [0],
        "cache_dir": str(cache_root / "hf"),
    }
    made = (await client.post("/containers", json=spec)).json()
    assert made["command"].startswith("docker run -d \\\n  --gpus")
    assert (await client.get("/containers/qwen")).json()["command"] == made["command"]
