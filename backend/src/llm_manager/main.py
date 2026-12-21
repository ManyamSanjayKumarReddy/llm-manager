"""Application factory and startup/shutdown wiring."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import Depends, FastAPI
from tortoise.contrib.fastapi import RegisterTortoise

from llm_manager.api.container import build_container
from llm_manager.api.deps import require_leader
from llm_manager.api.errors import register_exception_handlers
from llm_manager.api.mcp import mount_mcp
from llm_manager.api.middleware import OriginCheckMiddleware, SecurityHeadersMiddleware
from llm_manager.api.routers import (
    access_tokens,
    agent_connect,
    api_keys,
    auth,
    containers,
    fit,
    health,
    install,
    models,
    proxy,
    readonly,
    requirements,
    scheduling,
    servers,
    status,
    usage,
    users,
)
from llm_manager.api.spa import SpaStaticFiles
from llm_manager.core.logging import configure_logging, keep_query_parameters_out_of_logs
from llm_manager.core.models_config import EngineConfig
from llm_manager.core.settings import Settings, get_settings
from llm_manager.db.config import build_tortoise_config
from llm_manager.db.models import Server
from llm_manager.engine import Manager
from llm_manager.engine.backend import VllmBackend
from llm_manager.services.alerts import AlertWatcher
from llm_manager.services.leader import leadership
from llm_manager.services.maintenance import run_maintenance
from llm_manager.services.models import ModelStore
from llm_manager.services.scheduler_settings import stored_engine_config
from llm_manager.services.tunnel import Hub, TunnelRouter

_CONNECT_TIMEOUT_S = 5.0
_WRITE_TIMEOUT_S = 30.0
_LEADER_CHECK_S = 5.0  # the leader checks it still has the lock; the others try to take it
_GPU_TIME_EVERY_S = 30.0  # how often the GPU time of the models is written down
# Connections to the models. Requests may run for any length of time, so enough of them stuck
# (a hung model, callers that left) used up the 100 httpx allows, and then the health checks, which
# shared the pool, timed out waiting for a connection: every model was marked down (2026-12-21).
# Health checks and sleep/wake calls therefore have a pool of their own, which requests cannot fill.
_REQUEST_LIMITS = httpx.Limits(max_connections=400, max_keepalive_connections=50)
_CONTROL_LIMITS = httpx.Limits(max_connections=50, max_keepalive_connections=20)


def _model_client(tunnels: Hub, limits: httpx.Limits) -> httpx.AsyncClient:
    """A client for the models' containers; tunnelled servers are reached by their connection."""
    return httpx.AsyncClient(
        transport=TunnelRouter(tunnels, httpx.AsyncHTTPTransport(limits=limits)),
        timeout=httpx.Timeout(
            connect=_CONNECT_TIMEOUT_S, read=None, write=_WRITE_TIMEOUT_S, pool=None
        ),
    )


log = logging.getLogger(__name__)


async def _run_manager(manager: Manager) -> None:
    """Check where every container is, then keep the idle-sleep reaper running."""
    try:
        await manager.startup()
    except Exception:
        # Requests are released either way; the reaper re-adopts containers it can reach later.
        log.exception("startup check failed")
    await manager.run_reaper()


async def _collect_gpu_time(manager: Manager) -> None:
    """Write down the models' GPU time every so often, until cancelled."""
    manager.discard_gpu_time()
    while True:
        await asyncio.sleep(_GPU_TIME_EVERY_S)
        manager.collect_gpu_time()


def create_app(
    settings: Settings,
    engine_config: EngineConfig | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
    hub: Hub | None = None,
    manage_orm: bool = True,
) -> FastAPI:
    """Build the application.

    Args:
        settings: Security and infrastructure settings.
        engine_config: Scheduler timings (tests); by default the saved ones, else ``settings``.
        http_client: Client used to reach the vLLM containers (tests inject a fake).
        hub: Holds the connections of agents that dial in (tests inject one their client uses).
        manage_orm: Connect to the database at startup. Tests that already did pass False.
    """
    keep_query_parameters_out_of_logs()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            if manage_orm:
                await stack.enter_async_context(
                    RegisterTortoise(app, config=build_tortoise_config(settings.database_url))
                )
            tunnels = hub or Hub()
            tunnels.set_tunneled(
                {row.name for row in await Server.filter(tunnel_token_hash__not_isnull=True)}
            )
            http = control = http_client  # tests inject one client for everything
            if http is None:
                http = _model_client(tunnels, _REQUEST_LIMITS)
                control = _model_client(tunnels, _CONTROL_LIMITS)
                stack.push_async_callback(http.aclose)
                stack.push_async_callback(control.aclose)
            control = control or http
            # Admins change the timings in the dashboard; they win over the environment.
            timings = engine_config or await stored_engine_config(settings)
            backend = VllmBackend(
                control,
                sleep_level=timings.sleep_level,
                sleep_timeout_s=timings.sleep_timeout_s,
                wake_timeout_s=timings.wake_timeout_s,
            )
            # Models are registered in the dashboard and kept in the database.
            models = await ModelStore.specs()
            container = build_container(
                settings, Manager(timings, backend, models, starting=True), http, tunnels
            )
            app.state.container = container
            await stack.enter_async_context(app.state.mcp.running())  # /api/mcp
            refreshes: set[asyncio.Task[None]] = set()

            def agent_connected(server: str) -> None:
                """Look at the server's models at once: they were unreachable until now."""
                for model in container.manager.models.values():
                    if model.spec.server == server:
                        task = asyncio.create_task(container.manager.refresh(model.name))
                        refreshes.add(task)
                        task.add_done_callback(refreshes.discard)

            tunnels.on_connected = agent_connected
            container.manager.diagnose = container.containers.diagnose
            container.manager.restart_container = container.containers.restart_for_model
            container.manager.event_sink = container.recorder.record_event
            container.manager.gpu_time_sink = container.recorder.record_gpu_time

            background = [
                asyncio.create_task(container.recorder.run(), name="recorder"),
                asyncio.create_task(run_maintenance(settings), name="maintenance"),
            ]
            # Only the process that holds the database lock runs the scheduler (see ``leader``).
            leadership.configure(settings.database_url)
            running: list[asyncio.Task[None]] = []

            async def lead() -> None:
                """Start the scheduler; the server answers at once, requests wait for startup."""
                await ModelStore.restore_holds(container.manager)  # stopped by a person: leave be
                running.append(asyncio.create_task(_run_manager(container.manager), name="manager"))
                watcher = AlertWatcher(
                    container.manager, tunnels, allow_private=settings.alert_webhook_allow_private
                )
                running.append(asyncio.create_task(watcher.run(), name="alerts"))
                meter = _collect_gpu_time(container.manager)
                running.append(asyncio.create_task(meter, name="gpu-time"))

            async def step_down() -> None:
                for task in running:
                    task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.gather(*running)
                running.clear()

            async def watch_lock() -> None:
                """The leader checks it still holds the lock; the others try to take it."""
                while True:
                    await asyncio.sleep(_LEADER_CHECK_S)
                    try:
                        if leadership.held:
                            if not await leadership.still_held():
                                log.error("Wakeful lost its database lock: stopping here")
                                container.manager.collect_gpu_time()
                                await step_down()
                        elif await leadership.try_acquire():
                            log.warning("Wakeful took over: this process now runs it")
                            await lead()
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        log.exception("leader check failed")

            if await leadership.try_acquire():
                await lead()
            else:
                log.error(
                    "Wakeful is OFF in this process: another router process holds the database "
                    "lock. Run ONE process. This one keeps asking and takes over if it stops."
                )
            if leadership.enabled:
                background.append(asyncio.create_task(watch_lock(), name="leader"))
            try:
                yield
            finally:
                if running:  # leading: the last stretch, before the recorder writes its last
                    container.manager.collect_gpu_time()
                for task in background:
                    task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.gather(*background)
                await step_down()
                await container.manager.aclose()
                await leadership.release()

    # The interactive API docs are switched off: this is an internal tool, so there is no
    # reason to publish its schema.
    app = FastAPI(
        title="llm-manager",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # The last middleware added is the outermost one.
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.allowed_origins)
    app.add_middleware(SecurityHeadersMiddleware, hsts=settings.cookie_secure)
    register_exception_handlers(app)
    for module in (health, install, agent_connect, auth):
        app.include_router(module.router)
    # Everything that needs the scheduler answers 503 in a process that does not run it.
    for module in (
        users,
        api_keys,
        servers,
        containers,
        fit,
        models,
        scheduling,
        status,
        usage,
        requirements,
        access_tokens,
        readonly,
        proxy,
    ):
        app.include_router(module.router, dependencies=[Depends(require_leader)])
    app.state.mcp = mount_mcp(app)
    dist = settings.web_dist_path
    if dist is not None and (dist / "index.html").is_file():
        # Mounted last, so every API route above wins.
        app.mount("/", SpaStaticFiles(directory=dist), name="dashboard")
    return app


def app_from_env() -> FastAPI:
    """Entry point for ``uvicorn --factory llm_manager.main:app_from_env``."""
    settings = get_settings()
    configure_logging(settings.log_level)
    return create_app(settings)
