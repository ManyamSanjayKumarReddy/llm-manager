"""The agent's HTTP interface. Everything except ``/healthz`` needs the bearer token."""

import asyncio
import contextlib
import hmac
import logging
from collections.abc import AsyncIterator
from typing import Annotated, Protocol

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response

from wakeful_agent import __version__
from wakeful_agent.boot import WAITING_MESSAGE, BootOrder
from wakeful_agent.docker import Docker
from wakeful_agent.errors import AgentError, NotFoundError
from wakeful_agent.schemas import (
    ContainerOut,
    HealthOut,
    HostOut,
    HostSystem,
    LogsOut,
    PreflightOut,
    PreviewOut,
    SettingsOut,
    SystemOut,
)
from wakeful_agent.settings import Settings
from wakeful_agent.spec import (
    ContainerChanges,
    ContainerSpec,
    build_run,
    check_image,
    spec_from_inspect,
    with_changes,
)
from wakeful_agent.tunnel import Tunnel

log = logging.getLogger(__name__)

_MAX_TAIL = 2000


class Host(Protocol):
    """Reads GPU, memory and disk figures."""

    async def read(self) -> HostOut:
        """The current figures."""
        ...

    def listening_ports(self) -> list[int]:
        """TCP ports something on this server already listens on."""
        ...

    async def system(self) -> HostSystem:
        """OS, kernel, driver and CUDA versions, and whether Hugging Face answers."""
        ...


def create_app(
    settings: Settings, docker: Docker, host: Host, boot: BootOrder | None = None
) -> FastAPI:
    """The agent, wired to a Docker and a host reader.

    ``boot`` sorts out the models that share a GPU after the machine starts (None: not at all).
    """

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        tasks: list[asyncio.Task[None]] = []
        # With AGENT_CONNECT_URL the agent also dials out to Wakeful for as long as it runs.
        if settings.connect_url:
            tasks.append(asyncio.create_task(Tunnel(settings, app, docker).run(), name="tunnel"))
        if boot is not None:
            tasks.append(asyncio.create_task(boot.run(), name="boot-order"))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(
        title="Wakeful agent",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    token = settings.token.encode()
    changes_lock = asyncio.Lock()  # one container change at a time

    def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
        supplied = (authorization or "").removeprefix("Bearer ").strip().encode()
        if not hmac.compare_digest(supplied, token):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "wrong or missing token")

    auth = [Depends(require_token)]

    @app.exception_handler(AgentError)
    async def _agent_error(_: Request, error: AgentError) -> JSONResponse:
        return JSONResponse({"detail": error.message}, status_code=error.status)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, error: RequestValidationError) -> JSONResponse:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'][1:]) or 'body'}: {e['msg']}"
            for e in error.errors()
        )
        return JSONResponse({"detail": problems}, status_code=422)

    @app.get("/healthz")
    async def healthz() -> HealthOut:
        return HealthOut(ok=True, version=__version__)

    @app.get("/host", dependencies=auth)
    async def read_host() -> HostOut:
        return await host.read()

    @app.get("/system", dependencies=auth)
    async def system(image: Annotated[str | None, Query(max_length=200)] = None) -> SystemOut:
        """What "Verify this server" needs besides ``/host``. ``image``: is it here already?"""
        facts = await host.system()
        engine = await docker.engine()
        present: bool | None = None
        if image:
            check_image(image, settings)  # a bad name is refused, not handed to docker
            present = await docker.image_present(image)
        return SystemOut(
            os_name=facts.os_name,
            kernel=facts.kernel,
            docker_version=engine.version,
            docker_runtimes=engine.runtimes,
            driver_version=facts.driver_version,
            cuda_version=facts.cuda_version,
            image_present=present,
            hub_reachable=facts.hub_reachable,
        )

    @app.get("/preflight", dependencies=auth)
    async def preflight() -> PreflightOut:
        return PreflightOut(listening_ports=host.listening_ports(), containers=await docker.seen())

    @app.get("/containers", dependencies=auth)
    async def list_containers() -> list[ContainerOut]:
        return [_marked(c) for c in await docker.list()]

    @app.get("/containers/{name}", dependencies=auth)
    async def get_container(name: str) -> ContainerOut:
        return _marked(await docker.get(name))

    def _marked(container: ContainerOut) -> ContainerOut:
        waiting = boot is not None and boot.is_waiting(container.name)
        return container.model_copy(update={"waiting_for_turn": True}) if waiting else container

    async def _ensure_unused(name: str) -> None:
        try:
            await docker.get(name)
        except NotFoundError:
            return
        raise AgentError(f"a container called '{name}' already exists", 409)

    @app.post("/containers/preview", dependencies=auth)
    async def preview_container(spec: ContainerSpec) -> PreviewOut:
        """The command that would create this container, by the same rules; nothing is started."""
        return PreviewOut(command=build_run(spec, settings).text)

    @app.post("/containers", dependencies=auth, status_code=status.HTTP_201_CREATED)
    async def create_container(spec: ContainerSpec) -> ContainerOut:
        command = build_run(spec, settings)
        await _ensure_unused(spec.name)
        if not await docker.image_present(spec.image):
            # Not under the lock: downloading can take minutes and must not hold up other changes.
            log.info("downloading image %s for %s", spec.image, spec.name)
            await docker.pull(spec.image)
        async with changes_lock:
            await _ensure_unused(spec.name)
            try:
                await docker.run(command)
            except AgentError:
                # Docker may leave a half-made container behind (for example when the GPU driver
                # is missing); it would block the next try with "already exists". Only a container
                # this agent manages can be removed, so a name taken by someone else is left alone.
                with contextlib.suppress(AgentError):
                    await docker.remove(spec.name)
                raise
            log.info("created container %s (%s) on port %s", spec.name, spec.image, spec.port)
        return await docker.get(spec.name)

    async def _new_spec(name: str, changes: ContainerChanges) -> tuple[ContainerSpec, bool]:
        """The container's settings with ``changes`` applied, and whether it is running now."""
        item = await docker.raw(name)
        spec = with_changes(spec_from_inspect(item), changes)
        return spec, bool((item.get("State") or {}).get("Running"))

    @app.get("/containers/{name}/settings", dependencies=auth)
    async def container_settings(name: str) -> SettingsOut:
        """What the container was created with (never its key or token, only whether set)."""
        spec = spec_from_inspect(await docker.raw(name))
        return SettingsOut(
            **spec.model_dump(exclude={"api_key", "hf_token"}),
            has_api_key=spec.api_key is not None,
            has_hf_token=spec.hf_token is not None,
        )

    @app.post("/containers/{name}/recreate/preview", dependencies=auth)
    async def preview_recreate(name: str, changes: ContainerChanges) -> PreviewOut:
        """The command the recreated container would be made with; nothing is touched."""
        spec, _ = await _new_spec(name, changes)
        return PreviewOut(command=build_run(spec, settings).text)

    @app.post("/containers/{name}/recreate", dependencies=auth)
    async def recreate_container(name: str, changes: ContainerChanges) -> ContainerOut:
        """Replace the container by one made from its own settings plus ``changes``.

        Everything is checked before anything is touched. The old container is stopped and kept
        under another name until the new one has started; if that fails, it is put back.
        """
        spec, was_running = await _new_spec(name, changes)
        command = build_run(spec, settings)
        _released(name)  # replaced by hand: the boot order must not start the old one
        if not await docker.image_present(spec.image):
            log.info("downloading image %s for %s", spec.image, name)
            await docker.pull(spec.image)  # not under the lock: it can take minutes
        parked = f"{name}.replaced"
        async with changes_lock:
            with contextlib.suppress(AgentError):
                await docker.remove(parked)  # left over from an interrupted attempt
            await docker.stop(name)
            await docker.rename(name, parked)
            try:
                await docker.run(command)
            except AgentError:
                with contextlib.suppress(AgentError):
                    await docker.remove(name)  # a half-made new one
                await docker.rename(parked, name)
                if was_running:
                    with contextlib.suppress(AgentError):
                        await docker.start(name)
                raise
            await docker.remove(parked)
            log.info("recreated container %s (%s)", name, spec.image)
        return await docker.get(name)

    def _not_waiting(name: str) -> None:
        if boot is not None and boot.is_waiting(name):
            raise AgentError(WAITING_MESSAGE, 409)

    def _released(name: str) -> None:
        if boot is not None:
            boot.release(name)

    @app.post("/containers/{name}/start", dependencies=auth)
    async def start_container(name: str) -> ContainerOut:
        _not_waiting(name)
        async with changes_lock:
            await docker.start(name)
        return await docker.get(name)

    @app.post("/containers/{name}/stop", dependencies=auth)
    async def stop_container(name: str) -> ContainerOut:
        _released(name)  # a person stopped it: it must not be started later
        async with changes_lock:
            await docker.stop(name)
        return await docker.get(name)

    @app.post("/containers/{name}/restart", dependencies=auth)
    async def restart_container(name: str) -> ContainerOut:
        _not_waiting(name)
        async with changes_lock:
            await docker.restart(name)
        return await docker.get(name)

    @app.delete("/containers/{name}", dependencies=auth, status_code=status.HTTP_204_NO_CONTENT)
    async def remove_container(name: str) -> Response:
        _released(name)
        async with changes_lock:
            await docker.remove(name)
        log.info("removed container %s", name)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @app.get("/containers/{name}/logs", dependencies=auth)
    async def container_logs(
        name: str, tail: Annotated[int, Query(ge=1, le=_MAX_TAIL)] = 200
    ) -> LogsOut:
        text, truncated = await docker.logs(name, tail)
        return LogsOut(name=name, text=text, truncated=truncated)

    return app
