"""An in-memory Docker and host reader, so the agent is tested without Docker or GPUs."""

from typing import Any

from wakeful_agent.errors import AgentError, NotFoundError
from wakeful_agent.schemas import (
    ContainerOut,
    DockerEngine,
    GpuOut,
    HostOut,
    HostSystem,
    SeenContainer,
)
from wakeful_agent.spec import (
    LABEL_COMMAND,
    LABEL_GPUS,
    LABEL_MODEL,
    LABEL_PORT,
    RunCommand,
    decode_label,
)


def inspect_of(command: RunCommand, *, running: bool = True) -> dict[str, Any]:
    """What ``docker inspect`` would say about the container this command makes (the parts used)."""
    argv, env = command.argv, command.env
    image_at = argv.index("--ipc=host") + 1
    labels: dict[str, str] = {}
    env_list: list[str] = []
    mounts: list[dict[str, str]] = []
    host: dict[str, Any] = {"RestartPolicy": {"Name": "no"}}
    for i, arg in enumerate(argv[:image_at]):
        value = argv[i + 1] if i + 1 < len(argv) else ""
        if arg == "--label":
            key, _, text = value.partition("=")
            labels[key] = text
        elif arg == "-e":  # "-e NAME" takes the value from docker's own environment
            env_list.append(value if "=" in value else f"{value}={env[value]}")
        elif arg == "-v":
            source, _, rest = value.partition(":")
            mounts.append({"Source": source, "Destination": rest})
        elif arg == "--restart":
            host["RestartPolicy"] = {"Name": value}
        elif arg == "--memory":
            host["Memory"] = int(value.removesuffix("g")) * 2**30
        elif arg == "--cpus":
            host["NanoCpus"] = int(float(value) * 1e9)
    return {
        "Name": "/" + argv[argv.index("--name") + 1],
        "Created": "2026-11-17T00:00:00Z",
        "State": {"Running": running, "Status": "running" if running else "exited"},
        "Config": {
            "Image": argv[image_at],
            "Labels": labels,
            "Env": env_list,
            "Cmd": argv[image_at + 1 :],
        },
        "HostConfig": host,
        "Mounts": mounts,
    }


class FakeDocker:
    """Containers kept in a dict; ``foreign`` holds ones the agent did not create."""

    def __init__(self, images: set[str] | None = None) -> None:
        self.images = images if images is not None else {"vllm/vllm-openai:v0.10.1"}
        self.containers: dict[str, ContainerOut] = {}
        self.foreign: set[str] = {"production-db", "other-vllm"}
        self.foreign_ports: dict[str, list[int]] = {"other-vllm": [8025]}
        self.runs: list[RunCommand] = []
        self.pulls: list[str] = []
        self.run_fails_after_creating = False
        self.unpullable: set[str] = set()
        self.calls: list[tuple[str, str]] = []
        self.commands: dict[str, RunCommand] = {}  # what made each container
        self.fail_next_run = False  # docker refuses to make the container at all

    def _managed(self, name: str) -> ContainerOut:
        if name not in self.containers:
            raise NotFoundError(name)
        return self.containers[name]

    async def seen(self) -> list[SeenContainer]:
        rows = [
            SeenContainer(
                name=c.name,
                image=c.image,
                running=c.running,
                ports=[c.port] if c.port else [],
                managed=True,
            )
            for c in self.containers.values()
        ]
        rows += [
            SeenContainer(
                name=n,
                image="postgres:16",
                running=True,
                ports=self.foreign_ports.get(n, []),
                managed=False,
            )
            for n in sorted(self.foreign)
        ]
        return rows

    async def list(self) -> list[ContainerOut]:
        return sorted(self.containers.values(), key=lambda c: c.name)

    async def get(self, name: str) -> ContainerOut:
        return self._managed(name)

    async def image_present(self, image: str) -> bool:
        return image in self.images

    async def engine(self) -> DockerEngine:
        return DockerEngine(version="27.3.1", runtimes=["runc", "nvidia"])

    async def pull(self, image: str) -> None:
        self.pulls.append(image)
        if image in self.unpullable:
            raise AgentError(f"docker pull failed: {image} not found", 502)
        self.images.add(image)

    async def raw(self, name: str) -> dict[str, Any]:
        container = self._managed(name)
        return inspect_of(self.commands[name], running=container.running)

    async def rename(self, name: str, new_name: str) -> None:
        self._managed(name)
        self.calls.append(("rename", f"{name} {new_name}"))
        self.containers[new_name] = self.containers.pop(name).model_copy(update={"name": new_name})
        self.commands[new_name] = self.commands.pop(name)

    async def run(self, command: RunCommand) -> None:
        self.runs.append(command)
        argv = command.argv
        name = argv[argv.index("--name") + 1]
        if self.fail_next_run:
            self.fail_next_run = False
            raise AgentError("docker run failed: no such device", 502)
        self.commands[name] = command
        if name in self.foreign:
            raise AgentError("docker run failed: name already in use", 502)
        labels = {
            a.split("=", 1)[0]: a.split("=", 1)[1]
            for i, a in enumerate(argv)
            if i > 0 and argv[i - 1] == "--label" and "=" in a
        }
        self.containers[name] = ContainerOut(
            name=name,
            state="running",
            running=True,
            status="running",
            image=argv[argv.index("--ipc=host") + 1],
            port=int(labels[LABEL_PORT]),
            gpus=[int(g) for g in labels[LABEL_GPUS].split(",")],
            model=labels[LABEL_MODEL],
            restart_policy="unless-stopped" if "--restart" in argv else "no",
            exit_code=None,
            oom_killed=False,
            created_at="2026-11-17T00:00:00Z",
            started_at="2026-11-17T00:00:01Z",
            command=decode_label(labels[LABEL_COMMAND]) if LABEL_COMMAND in labels else None,
        )
        if self.run_fails_after_creating:  # docker made the container, then could not start it
            raise AgentError("docker run failed: could not select device driver", 502)

    def _set(self, name: str, running: bool) -> None:
        old = self._managed(name)
        self.containers[name] = old.model_copy(
            update={
                "running": running,
                "state": "running" if running else "exited",
                "exit_code": None if running else 0,
            }
        )

    async def start(self, name: str) -> None:
        self._managed(name)
        self.calls.append(("start", name))
        self._set(name, running=True)

    async def stop(self, name: str) -> None:
        self._managed(name)
        self.calls.append(("stop", name))
        self._set(name, running=False)

    async def restart(self, name: str) -> None:
        self._managed(name)
        self.calls.append(("restart", name))
        self._set(name, running=True)

    async def remove(self, name: str) -> None:
        self._managed(name)
        self.calls.append(("remove", name))
        del self.containers[name]
        self.commands.pop(name, None)

    async def logs(self, name: str, tail: int) -> tuple[str, bool]:
        self._managed(name)
        return f"last {tail} lines of {name}\n", False


class FakeHost:
    """Fixed figures."""

    def listening_ports(self) -> list[int]:
        return [22, 8025]

    async def system(self) -> HostSystem:
        return HostSystem(
            os_name="Ubuntu 24.04.1 LTS",
            kernel="6.8.0-48-generic",
            driver_version="570.133.20",
            cuda_version="12.8",
            hub_reachable=True,
        )

    async def read(self) -> HostOut:
        return HostOut(
            gpus=[
                GpuOut(
                    index=0,
                    name="RTX 5060 Ti",
                    memory_used_mb=1000,
                    memory_total_mb=16311,
                    utilization_pct=3,
                    temperature_c=40,
                )
            ],
            gpu_error=None,
            ram_total_mb=64000,
            ram_available_mb=20000,
            swap_total_mb=26000,
            swap_used_mb=11000,
            disk_total_gb=900.0,
            disk_free_gb=400.0,
            disk_path="/root/.cache",
            cpu_count=16,
            load_1m=0.5,
        )
