"""The check made before a container is created, and the command preview."""

from typing import Any

from llm_manager.services.preflight import evaluate, free_port
from tests.conftest import PORTS, StackFactory
from tests.test_containers import admin, body, with_agent

HOST = {
    "gpus": [
        {"index": 0, "name": "L4", "memory_used_mb": 0, "memory_total_mb": 23034},
        {"index": 1, "name": "L4", "memory_used_mb": 20000, "memory_total_mb": 23034},
    ]
}
NONE: dict[str, Any] = {"listening_ports": [], "containers": []}


def check(**more: Any) -> Any:
    args: dict[str, Any] = {
        "port": 8025,
        "name": "qwen",
        "gpus": [0],
        "memory_share": 0.9,
        "preflight": NONE,
        "host": None,
        "model_ports": {},
    }
    return evaluate(**{**args, **more})


def test_free_port_skips_taken_ones() -> None:
    assert free_port({8025, 8026}) == 8027
    assert free_port(set()) == 8025


def test_a_port_held_by_a_foreign_container_is_an_error_with_its_name() -> None:
    seen = {
        "listening_ports": [8025],
        "containers": [
            {"name": "other-vllm", "image": "v", "running": True, "ports": [8025], "managed": False}
        ],
    }
    out = check(preflight=seen)
    assert not out.ok
    assert out.suggested_port == 8026
    assert "other-vllm" in out.findings[0].message
    assert "not created by Wakeful" in out.findings[0].message


def test_a_port_used_by_a_plain_program_and_a_stopped_models_port() -> None:
    plain = check(preflight={"listening_ports": [8025], "containers": []})
    assert "another program" in plain.findings[0].message
    out = check(model_ports={8025: "qwen-7b"})
    assert not out.ok
    assert "qwen-7b" in out.findings[0].message
    assert out.suggested_port == 8026


def test_name_in_use_and_unknown_gpu_are_errors() -> None:
    taken = {
        "listening_ports": [],
        "containers": [
            {"name": "qwen", "image": "i", "running": False, "ports": [], "managed": False}
        ],
    }
    assert not check(preflight=taken).ok
    assert not check(gpus=[5], host=HOST).ok


def test_gpu_memory_is_only_a_warning_and_names_possible_holders() -> None:
    seen = {
        "listening_ports": [],
        "containers": [
            {"name": "other-vllm", "image": "v", "running": True, "ports": [], "managed": False}
        ],
    }
    out = check(gpus=[1], host=HOST, preflight=seen)
    assert out.ok
    text = " ".join(f.message for f in out.findings)
    assert "refuse to start" in text
    assert "other-vllm" in text
    assert check(gpus=[0], host=HOST).findings == []


async def test_the_endpoint_flags_a_taken_port_and_names_the_holder(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    agent.foreign = [{"name": "other-vllm", "image": "v", "ports": [PORTS["d"]]}]
    url = f"/api/servers/this-server/preflight?port={PORTS['d']}&gpus=2&name=vllm-new"
    out = (await client.get(url)).json()
    assert out["checked"] is True
    assert out["ok"] is False
    assert "other-vllm" in out["findings"][0]["message"]
    free = (await client.get("/api/servers/this-server/preflight?port=9100&gpus=0")).json()
    assert free["ok"] is True


async def test_the_command_preview_comes_from_the_agent_and_the_secret_stays_hidden(
    make_stack: StackFactory,
) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    shown = await client.post(
        "/api/servers/this-server/containers/preview", json=body(api_key="sk-secret")
    )
    assert shown.status_code == 200
    assert "docker run" in shown.json()["command"]
    assert agent.previewed is not None
    assert agent.previewed["api_key"] == "sk-secret"  # the agent masks it, not the router
    assert "sk-secret" not in shown.text
