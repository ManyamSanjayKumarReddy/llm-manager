"""Looks at a GPU server and says what would stop models from running well on it.

The agent reports plain facts (``/host``, ``/system``); the rules below are pure functions of
those facts and of the numbers in ``core/requirements.py``, so they are easy to test and the page
that lists the requirements can never disagree with them.
"""

from datetime import UTC, datetime

from llm_manager.core import requirements as req
from llm_manager.db.models import Server
from llm_manager.schemas.containers import HostOut
from llm_manager.schemas.verify import CheckOut, Level, SystemOut, VerifyOut
from llm_manager.services.audit import AuditService
from llm_manager.services.containers import ContainerService
from llm_manager.services.servers import ServerService

_MB_PER_GB = 1024


def _check(check_id: str, level: Level, detail: str, fix: str | None = None) -> CheckOut:
    title = next((r.title for r in req.REQUIREMENTS if r.id == check_id), check_id)
    return CheckOut(id=check_id, title=title, level=level, detail=detail, fix=fix)


def _gpus(host: HostOut, expected: int) -> list[CheckOut]:
    if host.gpu_error or not host.gpus:
        reason = host.gpu_error or "nvidia-smi listed no GPUs"
        return [
            _check(
                "gpu",
                "fail",
                f"No GPU could be read: {reason}",
                "Check that `nvidia-smi` works on the server. If the driver is missing, run the "
                "install command there again: on Ubuntu it offers to install it.",
            )
        ]
    found = len(host.gpus)
    names = ", ".join(sorted({g.name for g in host.gpus}))
    if found != expected:
        return [
            _check(
                "gpu",
                "warn",
                f"Found {found} GPU(s) ({names}) but this server is registered with {expected}.",
                "Change the GPU count of the server on the Servers page, or fix the machine.",
            )
        ]
    return [_check("gpu", "pass", f"{found} GPU(s): {names}.")]


def _busy_gpus(host: HostOut) -> list[CheckOut]:
    busy = [
        g
        for g in host.gpus
        if g.memory_total_mb and g.memory_used_mb / g.memory_total_mb > req.BUSY_GPU_FRACTION
    ]
    if not busy:
        return []
    used = ", ".join(f"GPU {g.index}: {g.memory_used_mb / _MB_PER_GB:.1f} GB" for g in busy)
    return [
        CheckOut(
            id="gpu_free",
            title="GPU memory is free",
            level="warn",
            detail=f"Something already uses GPU memory ({used}). Models on those GPUs get less.",
            fix="Stop what uses the memory, or give the models a smaller memory share.",
        )
    ]


def _driver(system: SystemOut) -> list[CheckOut]:
    if not system.driver_version:
        return [
            _check(
                "driver",
                "warn",
                "The NVIDIA driver version could not be read.",
                "Check that `nvidia-smi` works on the server.",
            )
        ]
    cuda = f", CUDA {system.cuda_version}" if system.cuda_version else ""
    detail = f"Driver {system.driver_version}{cuda}."
    major = system.driver_version.split(".")[0]
    if major.isdigit() and int(major) < req.MIN_DRIVER_MAJOR:
        return [
            _check(
                "driver",
                "warn",
                f"{detail} Older than {req.MIN_DRIVER_MAJOR}.",
                f"Update the NVIDIA driver to {req.MIN_DRIVER_MAJOR} or newer, then reboot.",
            )
        ]
    return [_check("driver", "pass", detail)]


def _docker(system: SystemOut) -> list[CheckOut]:
    if not system.docker_version:
        return [
            _check(
                "docker",
                "fail",
                "Docker did not answer.",
                "Install Docker and start it (`systemctl start docker`).",
            )
        ]
    checks = [_check("docker", "pass", f"Docker {system.docker_version}.")]
    if "nvidia" not in system.docker_runtimes:
        checks.append(
            CheckOut(
                id="nvidia_runtime",
                title="Docker has the NVIDIA runtime",
                level="fail",
                detail="Docker has no `nvidia` runtime, so containers cannot use the GPUs.",
                fix="Run the install command on the server again: it offers to install the "
                "NVIDIA Container Toolkit. By hand: install it, run "
                "`nvidia-ctk runtime configure --runtime=docker`, restart Docker, then run "
                "the install command again.",
            )
        )
    return checks


def _image(system: SystemOut) -> list[CheckOut]:
    if system.image_present is None:
        return []
    if system.image_present:
        return [_check("image", "pass", "The vLLM image is already on this server.")]
    return [
        _check(
            "image",
            "warn",
            "The vLLM image is not on this server yet.",
            "It is downloaded when the first container is created (a few GB, a few minutes). "
            "Run `docker pull` for it now to avoid the wait.",
        )
    ]


def _ram(host: HostOut) -> list[CheckOut]:
    gpu_mb = sum(g.memory_total_mb for g in host.gpus)
    if not gpu_mb:
        return []
    ram = (
        f"{host.ram_total_mb / _MB_PER_GB:.0f} GB of RAM, "
        f"{gpu_mb / _MB_PER_GB:.0f} GB of GPU memory"
    )
    if host.ram_total_mb < gpu_mb:
        return [
            _check(
                "ram",
                "warn",
                f"{ram}. Sleeping models keep their weights in RAM, so not all of them fit.",
                "Add RAM, or expect fewer models to be able to sleep at once.",
            )
        ]
    return [_check("ram", "pass", f"{ram}.")]


def _disk(host: HostOut) -> list[CheckOut]:
    free = f"{host.disk_free_gb:g} GB free in {host.disk_path}"
    if host.disk_free_gb < req.DISK_FAIL_FREE_GB:
        level: Level = "fail"
    elif host.disk_free_gb < req.DISK_WARN_FREE_GB:
        level = "warn"
    else:
        return [_check("disk", "pass", f"{free}.")]
    return [
        _check(
            "disk",
            level,
            f"Only {free}. A model is often 10 to 40 GB.",
            "Free up space or point the model cache at a larger disk.",
        )
    ]


def _hub(system: SystemOut) -> list[CheckOut]:
    if system.hub_reachable:
        return [_check("hub", "pass", "huggingface.co answers from this server.")]
    return [
        _check(
            "hub",
            "warn",
            "huggingface.co does not answer from this server.",
            "Allow outbound HTTPS to huggingface.co, or fill the model cache by hand.",
        )
    ]


def evaluate(host: HostOut, system: SystemOut | None, *, expected_gpus: int) -> list[CheckOut]:
    """Every check for one server, in the order they are shown."""
    checks = _gpus(host, expected_gpus) + _busy_gpus(host)
    if system is None:
        checks.append(
            CheckOut(
                id="agent",
                title="The agent is up to date",
                level="warn",
                detail="This server's agent is too old to report its software, so the driver, "
                "Docker and download checks were skipped.",
                fix="Update the agent (run the install command on the server again).",
            )
        )
    else:
        checks += _driver(system) + _docker(system) + _image(system) + _hub(system)
        if system.os_name or system.kernel:
            kernel = f" (kernel {system.kernel})" if system.kernel else ""
            checks.append(
                CheckOut(
                    id="os",
                    title="Operating system",
                    level="pass",
                    detail=f"{system.os_name or 'Linux'}{kernel}.",
                )
            )
    return checks + _ram(host) + _disk(host)


class VerifyService:
    """Runs the checks on a server and remembers whether it passed."""

    def __init__(self, containers: ContainerService, audit: AuditService, image: str) -> None:
        self._containers = containers
        self._audit = audit
        self._image = image

    async def inspect(self, server_name: str) -> VerifyOut:
        """Look at the server through its agent. Records nothing."""
        server: Server = await ServerService.get(server_name)
        host = await self._containers.host(server_name)
        system = await self._containers.system(server_name, self._image)
        checks = evaluate(host, system, expected_gpus=server.gpu_count)
        failures = sum(1 for c in checks if c.level == "fail")
        warnings = sum(1 for c in checks if c.level == "warn")
        return VerifyOut(
            server=server_name,
            checked_at=datetime.now(UTC),
            ok=failures == 0,
            failures=failures,
            warnings=warnings,
            checks=checks,
        )

    async def run(self, server_name: str, *, actor: str, ip: str | None) -> VerifyOut:
        """``inspect``, and remember on the server whether it passed (no failures)."""
        result = await self.inspect(server_name)
        server = await ServerService.get(server_name)
        server.verified_at = result.checked_at if result.ok else None
        await server.save(update_fields=["verified_at"])
        await self._audit.record(
            actor,
            "server.verify",
            target=server_name,
            ip=ip,
            detail="passed" if result.ok else f"{result.failures} failed",
        )
        return result
