"""What the agent answers with."""

from pydantic import BaseModel


class ContainerOut(BaseModel):
    """A container this agent created."""

    name: str
    state: str  # running, exited, restarting, created, paused, dead
    running: bool
    status: str  # what docker would print, e.g. "Up 3 hours"
    image: str
    port: int | None
    gpus: list[int]
    model: str | None
    restart_policy: str
    exit_code: int | None
    oom_killed: bool
    created_at: str
    started_at: str | None
    command: str | None = (
        None  # the docker run command it was made with (None: made before this was kept)
    )
    waiting_for_turn: bool = False  # held back after the server started: models on a GPU take turns


class SettingsOut(BaseModel):
    """What a container was created with. The key and token are never sent, only whether set."""

    name: str
    model: str
    image: str
    port: int
    gpus: list[int]
    cache_dir: str
    has_api_key: bool
    has_hf_token: bool
    max_model_len: int
    max_num_seqs: int
    memory_share: float
    allow_long_context: bool
    tool_calling: bool
    tool_parser: str
    auto_restart: bool
    extra_args: str
    memory_gb: int | None
    cpus: float | None


class LogsOut(BaseModel):
    """The tail of a container's output."""

    name: str
    text: str
    truncated: bool


class GpuOut(BaseModel):
    """One GPU as ``nvidia-smi`` reports it."""

    index: int
    name: str
    memory_used_mb: int
    memory_total_mb: int
    utilization_pct: int
    temperature_c: int | None


class HostOut(BaseModel):
    """How loaded this server is."""

    gpus: list[GpuOut]
    gpu_error: str | None
    ram_total_mb: int
    ram_available_mb: int
    swap_total_mb: int
    swap_used_mb: int
    disk_total_gb: float
    disk_free_gb: float
    disk_path: str
    cpu_count: int
    load_1m: float


class HealthOut(BaseModel):
    """Answer of the open health check."""

    ok: bool
    version: str


class SeenContainer(BaseModel):
    """Any container on this server, ours or not: just enough to see what is in the way."""

    name: str
    image: str
    running: bool
    ports: list[int]  # host ports it publishes
    managed: bool  # created by this agent


class PreflightOut(BaseModel):
    """What is already using this server's ports (checked before a container is created)."""

    listening_ports: list[int]
    containers: list[SeenContainer]


class HostSystem(BaseModel):
    """What the machine itself says about its software (see ``Host.system``)."""

    os_name: str | None
    kernel: str | None
    driver_version: str | None  # the NVIDIA driver, e.g. "570.133.20"
    cuda_version: str | None  # the newest CUDA the driver supports, e.g. "12.8"
    hub_reachable: bool  # huggingface.co answers from here (models are downloaded from it)


class DockerEngine(BaseModel):
    """What Docker says about itself."""

    version: str | None
    runtimes: list[str]  # "nvidia" must be here for containers to see the GPUs


class SystemOut(BaseModel):
    """What "Verify this server" looks at, beyond the figures of ``/host``."""

    os_name: str | None
    kernel: str | None
    docker_version: str | None
    docker_runtimes: list[str]
    driver_version: str | None
    cuda_version: str | None
    image_present: bool | None  # None: no image was asked about
    hub_reachable: bool


class PreviewOut(BaseModel):
    """The command a container with these settings would be created with."""

    command: str
