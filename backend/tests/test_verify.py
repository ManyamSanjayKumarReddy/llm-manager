"""Verify this server: the rules, and the endpoint that runs them through a server's agent."""

from pathlib import Path
from typing import Any

import httpx

from llm_manager.core.requirements import REQUIREMENTS, render_markdown
from llm_manager.schemas.containers import HostOut
from llm_manager.schemas.verify import CheckOut, SystemOut
from llm_manager.services.verify import evaluate
from tests.conftest import Stack, StackFactory
from tests.test_containers import admin, with_agent

GPU = {
    "index": 0,
    "name": "RTX 4090",
    "memory_used_mb": 200,
    "memory_total_mb": 24000,
    "utilization_pct": 0,
    "temperature_c": 40,
}
HOST: dict[str, Any] = {
    "gpus": [GPU],
    "gpu_error": None,
    "ram_total_mb": 64000,
    "ram_available_mb": 50000,
    "swap_total_mb": 0,
    "swap_used_mb": 0,
    "disk_total_gb": 900.0,
    "disk_free_gb": 400.0,
    "disk_path": "/root/.cache",
    "cpu_count": 16,
    "load_1m": 0.5,
}
SYSTEM: dict[str, Any] = {
    "os_name": "Ubuntu 24.04.1 LTS",
    "kernel": "6.8.0",
    "docker_version": "27.3.1",
    "docker_runtimes": ["runc", "nvidia"],
    "driver_version": "570.133.20",
    "cuda_version": "12.8",
    "image_present": True,
    "hub_reachable": True,
}


def run(
    host: dict[str, Any] | None = None, system: dict[str, Any] | bool | None = True
) -> dict[str, CheckOut]:
    """The checks by id, for a machine with the given differences from a healthy one."""
    sys_facts = (
        None if system is None else {**SYSTEM, **(system if isinstance(system, dict) else {})}
    )
    checks = evaluate(
        HostOut.model_validate({**HOST, **(host or {})}),
        None if sys_facts is None else SystemOut.model_validate(sys_facts),
        expected_gpus=1,
    )
    return {c.id: c for c in checks}


def levels(checks: dict[str, CheckOut]) -> dict[str, str]:
    return {k: c.level for k, c in checks.items()}


def test_a_healthy_server_passes_every_check() -> None:
    checks = run()
    assert {c.level for c in checks.values()} == {"pass"}
    assert set(checks) == {"gpu", "driver", "docker", "image", "hub", "os", "ram", "disk"}


def test_no_readable_gpu_fails() -> None:
    checks = run({"gpus": [], "gpu_error": "nvidia-smi is not available"})
    assert checks["gpu"].level == "fail"
    assert "nvidia-smi is not available" in checks["gpu"].detail
    assert checks["gpu"].fix


def test_a_gpu_count_that_differs_from_the_registered_one_is_a_warning() -> None:
    checks = run({"gpus": [GPU, {**GPU, "index": 1}]})
    assert checks["gpu"].level == "warn"
    assert "registered with 1" in checks["gpu"].detail


def test_gpu_memory_already_in_use_is_a_warning() -> None:
    checks = run({"gpus": [{**GPU, "memory_used_mb": 12000}]})
    assert checks["gpu_free"].level == "warn"
    assert "GPU 0" in checks["gpu_free"].detail


def test_an_old_driver_is_a_warning_and_a_new_one_passes() -> None:
    assert run(system={"driver_version": "535.104.05"})["driver"].level == "warn"
    assert run(system={"driver_version": "580.65.06"})["driver"].level == "pass"
    assert run(system={"driver_version": None})["driver"].level == "warn"


def test_docker_without_the_nvidia_runtime_fails_with_the_fix() -> None:
    checks = run(system={"docker_runtimes": ["runc"]})
    assert checks["nvidia_runtime"].level == "fail"
    assert "nvidia-ctk" in (checks["nvidia_runtime"].fix or "")


def test_docker_that_does_not_answer_fails() -> None:
    assert run(system={"docker_version": None})["docker"].level == "fail"


def test_a_missing_image_or_hub_is_a_warning() -> None:
    assert run(system={"image_present": False})["image"].level == "warn"
    assert run(system={"hub_reachable": False})["hub"].level == "warn"


def test_no_image_question_means_no_image_check() -> None:
    assert "image" not in run(system={"image_present": None})


def test_less_ram_than_gpu_memory_is_a_warning() -> None:
    assert run({"ram_total_mb": 16000})["ram"].level == "warn"


def test_a_nearly_full_disk_warns_and_a_full_one_fails() -> None:
    assert run({"disk_free_gb": 30.0})["disk"].level == "warn"
    assert run({"disk_free_gb": 3.0})["disk"].level == "fail"


def test_an_agent_without_the_system_report_is_told_to_update() -> None:
    checks = run(system=None)
    assert checks["agent"].level == "warn"
    assert {"driver", "docker", "hub"}.isdisjoint(checks)  # skipped, not guessed
    assert checks["gpu"].level == "pass"  # the checks that can still be made are made


def test_every_check_that_has_a_requirement_uses_its_title() -> None:
    titles = {r.id: r.title for r in REQUIREMENTS}
    for check_id, check in run().items():
        if check_id in titles:
            assert check.title == titles[check_id]


def test_the_requirements_file_is_what_the_code_says() -> None:
    path = Path(__file__).resolve().parents[2] / "docs" / "REQUIREMENTS.md"
    assert path.read_text() == render_markdown(), (
        "docs/REQUIREMENTS.md is stale: run "
        "`python -m llm_manager.core.requirements > docs/REQUIREMENTS.md` in backend/"
    )


async def verified_at(client: httpx.AsyncClient) -> str | None:
    servers = (await client.get("/api/servers")).json()
    when: str | None = next(s for s in servers if s["name"] == "this-server")["verified_at"]
    return when


async def test_verifying_a_server_runs_the_checks_and_remembers_a_pass(
    make_stack: StackFactory,
) -> None:
    stack: Stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    assert await verified_at(client) is None
    result = await client.post("/api/servers/this-server/verify")
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True
    assert body["failures"] == 0
    ids = {c["id"] for c in body["checks"]}
    assert {"gpu", "driver", "docker", "ram", "disk"} <= ids
    gpu = next(c for c in body["checks"] if c["id"] == "gpu")
    assert gpu["level"] == "warn"  # the fake machine has 1 GPU, the server is registered with 8
    assert await verified_at(client) is not None

    assert agent.system_facts is not None
    agent.system_facts["docker_runtimes"] = ["runc"]  # the machine got worse
    again = await client.post("/api/servers/this-server/verify")
    assert again.json()["ok"] is False
    assert again.json()["failures"] == 1
    assert await verified_at(client) is None  # no longer verified


async def test_an_old_agent_still_gets_the_checks_it_can_do(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    agent = await with_agent(stack, client)
    agent.system_facts = None
    body = (await client.post("/api/servers/this-server/verify")).json()
    assert body["ok"] is True
    assert next(c for c in body["checks"] if c["id"] == "agent")["level"] == "warn"


async def test_a_server_without_an_agent_cannot_be_verified(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    refused = await client.post("/api/servers/this-server/verify")
    assert refused.status_code == 422
    assert "no agent" in refused.text
    assert (await client.post("/api/servers/nowhere/verify")).status_code == 404


async def test_verify_and_requirements_are_for_admins_only(make_stack: StackFactory) -> None:
    stack = await make_stack()
    anonymous = stack.anonymous()
    assert (await anonymous.post("/api/servers/this-server/verify")).status_code in {401, 403}
    assert (await anonymous.get("/api/requirements")).status_code in {401, 403}


async def test_the_requirements_are_listed(make_stack: StackFactory) -> None:
    stack = await make_stack()
    client = await admin(stack)
    listed = (await client.get("/api/requirements")).json()
    assert [r["id"] for r in listed] == [r.id for r in REQUIREMENTS]
    assert all(r["title"] and r["text"] for r in listed)
