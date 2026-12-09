"""After the server starts, load the models that share a GPU one at a time.

Docker starts every container that has a restart policy at the same moment when the machine boots.
vLLM takes its GPU memory while it loads, so two models on one GPU collide: the second runs out of
memory and crashes, and Docker keeps restarting it. Docker cannot be told an order, so the agent,
which starts a little later, sorts it out: for each group of containers that share a GPU it lets
one finish loading, puts it to sleep, then starts the next. Containers on different GPUs are not
held up by each other. Nothing happens when the agent starts long after the machine did (an
update, a restart), so a model that is serving is never touched.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from typing import Protocol

import httpx

from wakeful_agent.docker import Docker
from wakeful_agent.errors import AgentError
from wakeful_agent.schemas import ContainerOut
from wakeful_agent.settings import Settings

log = logging.getLogger(__name__)

_LIVE = {"running", "restarting", "created"}  # not stopped by a person, not dead
WAITING_MESSAGE = (
    "this model is waiting for its turn: the server has just started, and models on one GPU load "
    "one after the other. It starts by itself when the one before it is ready"
)


def read_uptime() -> float:
    """Seconds since the machine booted (the container sees the host's clock here)."""
    with open("/proc/uptime", encoding="ascii") as handle:
        return float(handle.read().split()[0])


class Engine(Protocol):
    """What the agent asks a vLLM container (a fake stands in for it in tests)."""

    async def healthy(self, port: int) -> bool:
        """Whether it answers: loaded and ready (awake or asleep)."""
        ...

    async def asleep(self, port: int, key: str | None) -> bool | None:
        """Whether it is asleep, or None when that cannot be told."""
        ...

    async def sleep(self, port: int, key: str | None) -> None:
        """Put it to sleep (level 1: weights wait in RAM, the GPU is nearly empty)."""
        ...


class HttpEngine:
    """The real thing: vLLM's own endpoints on 127.0.0.1."""

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(timeout=10.0)

    @staticmethod
    def _headers(key: str | None) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def healthy(self, port: int) -> bool:
        """Whether /health answers 200."""
        try:
            return (await self._http.get(f"http://127.0.0.1:{port}/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def asleep(self, port: int, key: str | None) -> bool | None:
        """What /is_sleeping says, or None."""
        try:
            reply = await self._http.get(
                f"http://127.0.0.1:{port}/is_sleeping", headers=self._headers(key)
            )
            return bool(reply.json().get("is_sleeping")) if reply.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def sleep(self, port: int, key: str | None) -> None:
        """POST /sleep?level=1."""
        reply = await self._http.post(
            f"http://127.0.0.1:{port}/sleep", params={"level": 1}, headers=self._headers(key)
        )
        reply.raise_for_status()


def _groups(containers: list[ContainerOut]) -> list[list[ContainerOut]]:
    """The containers split into sets that share a GPU, directly or through another one."""
    groups: list[tuple[set[int], list[ContainerOut]]] = []
    for container in containers:
        gpus = set(container.gpus)
        touching = [g for g in groups if g[0] & gpus]
        merged: tuple[set[int], list[ContainerOut]] = (gpus, [container])
        for group in touching:
            groups.remove(group)
            merged = (merged[0] | group[0], merged[1] + group[1])
        groups.append(merged)
    place = {c.name: i for i, c in enumerate(containers)}  # keep the order they came in
    return [sorted(members, key=lambda c: place[c.name]) for _, members in groups]


class BootOrder:
    """Starts the containers of one GPU in turn after the machine boots."""

    def __init__(
        self,
        settings: Settings,
        docker: Docker,
        engine: Engine,
        uptime: Callable[[], float] = read_uptime,
    ) -> None:
        self._settings, self._docker, self._engine, self._uptime = settings, docker, engine, uptime
        self._waiting: set[str] = set()

    def is_waiting(self, name: str) -> bool:
        """True while ``name`` was held back and has not had its turn yet."""
        return name in self._waiting

    def release(self, name: str) -> None:
        """A person stopped, removed or replaced it: it must not be started later."""
        self._waiting.discard(name)

    async def run(self) -> None:
        """Do nothing unless the machine has only just started; then sort out each GPU."""
        if not self._settings.boot_order:
            return
        try:
            up = self._uptime()
        except OSError:
            return  # cannot tell how long the machine has been up: do not touch anything
        if up > self._settings.boot_window_s:
            return
        try:
            live = [c for c in await self._docker.list() if c.state in _LIVE and c.port and c.gpus]
            work = [self._order(group) for group in _groups(live) if len(group) > 1]
            if work:
                log.info("the server started %.0f s ago: ordering models that share a GPU", up)
            await asyncio.gather(*work)
        except Exception:
            log.exception("could not put the models in order after the start")

    async def _key(self, name: str) -> str | None:
        env = (await self._docker.raw(name)).get("Config", {}).get("Env") or []
        return next((e.split("=", 1)[1] for e in env if e.startswith("VLLM_API_KEY=")), None)

    async def _order(self, group: list[ContainerOut]) -> None:
        """One set of containers on one GPU: all but one wait, then each takes a turn."""
        keys = {c.name: await self._key(c.name) for c in group}
        port = {c.name: int(c.port or 0) for c in group}
        loading: list[ContainerOut] = []
        for c in group:
            if not await self._engine.healthy(port[c.name]):
                loading.append(c)
            elif await self._engine.asleep(port[c.name], keys[c.name]) is not True:
                await self._put_to_sleep(c, port[c.name], keys[c.name])  # loaded, holds the GPU
        if len(loading) < 2:
            return  # nothing collides: one is loading and the rest are asleep
        loading.sort(key=lambda c: c.started_at or "")
        current, queue = loading[0], loading[1:]
        for c in queue:  # the others would only crash for lack of memory
            self._waiting.add(c.name)
            log.info("%s waits for its turn (%s is loading on the same GPU)", c.name, current.name)
            with contextlib.suppress(AgentError):
                await self._docker.stop(c.name)
        await self._until_ready(current, port[current.name], keys[current.name])
        for c in queue:
            if c.name not in self._waiting:
                continue  # someone dealt with it meanwhile
            self._waiting.discard(c.name)
            try:
                await self._docker.start(c.name)
            except AgentError as error:
                log.warning("could not start %s: %s", c.name, error.message)
                continue
            await self._until_ready(c, port[c.name], keys[c.name])

    async def _put_to_sleep(self, c: ContainerOut, port: int, key: str | None) -> None:
        try:
            await self._engine.sleep(port, key)
            log.info("%s is loaded: put to sleep so the next model can load", c.name)
        except (httpx.HTTPError, OSError) as error:
            log.warning("could not put %s to sleep: %s", c.name, error)

    async def _until_ready(self, c: ContainerOut, port: int, key: str | None) -> None:
        """Wait for it to load, then put it to sleep. If it never does, stop it and move on."""
        deadline = time.monotonic() + self._settings.boot_ready_s
        while time.monotonic() < deadline:
            if await self._engine.healthy(port):
                await self._put_to_sleep(c, port, key)
                return
            await asyncio.sleep(self._settings.boot_poll_s)
        log.warning(
            "%s did not finish loading in %.0f s: stopped", c.name, self._settings.boot_ready_s
        )
        with contextlib.suppress(AgentError):
            await self._docker.stop(c.name)


def start_in_background(boot: BootOrder) -> "asyncio.Task[None]":
    """Run the ordering without holding up the agent's own start."""
    return asyncio.create_task(boot.run(), name="boot-order")
