"""Fake vLLM containers that police the rules the engine must obey."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

USAGE = {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12}  # what every fake reports


class Ledger:
    """Shared 'GPU hardware': records every rule violation."""

    def __init__(self, gpus: dict[str, frozenset[int]]) -> None:
        self.gpus = gpus
        self.awake: set[str] = set()
        self.violations: list[str] = []

    def wake(self, name: str) -> None:
        for other in self.awake:
            if self.gpus[other] & self.gpus[name]:
                self.violations.append(f"{name} woke while {other} awake on a shared GPU")
        self.awake.add(name)

    def sleep(self, name: str) -> None:
        self.awake.discard(name)


class FakeVLLM:
    """Behaves like a vLLM container with sleep mode, and records misuse."""

    def __init__(
        self,
        name: str,
        ledger: Ledger,
        *,
        work_s: float = 0.02,
        wake_s: float = 0.02,
        sleep_s: float = 0.02,
    ) -> None:
        self.name, self.ledger = name, ledger
        self.work_s, self.wake_s, self.sleep_s = work_s, wake_s, sleep_s
        self.sleeping = False
        self.active = 0
        self.served = 0
        self.fail_wake = False
        self.ghost_until = (
            0.0  # like vLLM: an aborted request still occupies the engine for a moment
        )
        self.metrics_enabled = True
        # "live": counters move while busy; "frozen": vLLM keeps no stats; "missing": no counters
        self.counters = "live"
        self.fail_is_sleeping = 0  # the next N /is_sleeping calls fail
        self.version = "0.10.1"  # from 0.17 on, /sleep aborts running requests itself
        self.tokens = 0
        # Like `--enable-prompt-tokens-details`: answers say this many prompt tokens were cached.
        self.cached_tokens: int | None = None
        # vLLM's prefix cache counters: "gpu_" names (0.10), "" (later releases), None (absent).
        self.cache_names: str | None = "gpu_"
        self.cache_queries, self.cache_hits = 0, 0
        self.abort_lag_s = 0.0  # a cancelled request keeps the engine busy this long (see sleep)
        self.api_key: str | None = (
            None  # like `vllm serve --api-key`: protects everything but /health
        )
        self.last_model: str | None = None
        self.last_body: dict[str, Any] = {}
        self.seen: list[dict[str, Any]] = []  # every chat request body, in order
        # A scripted answer: called with the request body, returns the SSE events to stream.
        self.stream_for: Callable[[dict[str, Any]], list[bytes]] | None = None
        # (gate, after): the answer stalls until the gate is set. For a stream, ``after`` events
        # come first (0: the headers only); a plain answer waits before anything is sent.
        self.gate: tuple[asyncio.Event, int] | None = None
        ledger.wake(name)  # a fresh container starts awake, like the real thing
        self.app = self._build()

    def _build(self) -> FastAPI:
        app = FastAPI()

        @app.middleware("http")
        async def require_key(request: Request, call_next: Any) -> Response:
            wrong_key = request.headers.get("authorization") != f"Bearer {self.api_key}"
            if self.api_key and request.url.path != "/health" and wrong_key:
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            response: Response = await call_next(request)
            return response

        @app.post("/sleep")
        async def sleep(level: int = 1) -> JSONResponse:
            numbers = tuple(int(x) for x in self.version.split("+")[0].split(".")[:2])
            if numbers >= (0, 17) or "abortsleep" in self.version:
                self.ghost_until = 0.0  # the engine drops whatever it still held
            if self.active:
                self.ledger.violations.append(f"{self.name} slept with {self.active} in flight")
            if time.monotonic() < self.ghost_until:
                self.ledger.violations.append(
                    f"{self.name} slept while its engine was still running"
                )
            await asyncio.sleep(self.sleep_s)
            self.sleeping = True
            self.ledger.sleep(self.name)
            return JSONResponse({})

        @app.post("/wake_up")
        async def wake_up() -> JSONResponse:
            if self.fail_wake:
                return JSONResponse({"error": "boom"}, status_code=500)
            await asyncio.sleep(self.wake_s)
            if self.sleeping:
                self.sleeping = False
                self.ledger.wake(self.name)
            return JSONResponse({})

        @app.get("/version")
        async def version() -> dict[str, str]:
            return {"version": self.version}

        @app.get("/health")
        async def health() -> JSONResponse:
            return JSONResponse({})

        @app.get("/v1/models")
        async def models() -> dict[str, Any]:
            return {"data": [{"id": f"org/{self.name}"}]}

        @app.get("/metrics")
        async def metrics() -> Response:
            if not self.metrics_enabled:
                return JSONResponse({"error": "not found"}, status_code=404)
            busy = self.active > 0 or time.monotonic() < self.ghost_until
            if busy and self.counters == "live":
                self.tokens += 10  # the engine is working: its token counters move
            labels = f'{{engine="0",model_name="org/{self.name}"}}'
            # Like the real thing, the "running" gauge keeps its last value or stays 0: no use.
            text = f"vllm:num_requests_running{labels} 0.0\n"
            if self.counters != "missing":
                text += f"vllm:generation_tokens_total{labels} {self.tokens}.0\n"
                text += f"vllm:prompt_tokens_total{labels} 5.0\n"
                text += f"vllm:generation_tokens_created{labels} 1.7e9\n"
            if self.cache_names is not None:
                prefix = f"vllm:{self.cache_names}prefix_cache"
                text += f"{prefix}_queries_total{labels} {self.cache_queries}.0\n"
                text += f"{prefix}_hits_total{labels} {self.cache_hits}.0\n"
            return Response(text, media_type="text/plain")

        @app.get("/is_sleeping", response_model=None)
        async def is_sleeping() -> Response | dict[str, bool]:
            if self.fail_is_sleeping > 0:  # a loaded server that misses an answer
                self.fail_is_sleeping -= 1
                return JSONResponse({"error": "busy"}, status_code=503)
            return {"is_sleeping": self.sleeping}

        @app.post("/v1/chat/completions", response_model=None)
        async def chat(request: Request) -> Response | dict[str, Any]:
            body = await request.json()
            self.last_model = body.get("model")
            self.last_body = body
            self.seen.append(body)
            if self.sleeping:
                self.ledger.violations.append(f"{self.name} got a request while asleep")
                return JSONResponse({"error": "asleep"}, status_code=500)
            if self.gate is not None and not body.get("stream"):
                self.active += 1
                try:
                    await self.gate[0].wait()
                finally:
                    self.active -= 1
            self.active += 1
            try:
                await asyncio.sleep(body.get("work_s", self.work_s))
            except asyncio.CancelledError:
                self.ghost_until = max(self.ghost_until, time.monotonic() + self.abort_lag_s)
                raise
            finally:
                self.active -= 1
            self.served += 1
            if body.get("fail"):
                return JSONResponse({"error": "model error"}, status_code=500)
            if body.get("stream"):

                async def chunks() -> AsyncIterator[bytes]:
                    for i in range(3):
                        yield f"data: chunk{i}\n\n".encode()
                    if (body.get("stream_options") or {}).get("include_usage"):
                        # like vLLM: a last chunk with no choices that carries the totals
                        tail = f'"choices": [], "usage": {json.dumps(self.usage())}'
                        yield f'data: {{"id": "x", {tail}}}\n\n'.encode()
                    yield b"data: [DONE]\n\n"

                return StreamingResponse(chunks(), media_type="text/event-stream")
            return {
                "id": "x",
                "model": self.last_model,
                "served_by": self.name,
                "usage": self.usage(),
            }

        return app

    def usage(self) -> dict[str, Any]:
        """The usage every answer reports, with the cached prompt tokens if it says them.

        Like vLLM, the figure is left out when no prompt token was cached.
        """
        if not self.cached_tokens:
            return USAGE
        return {**USAGE, "prompt_tokens_details": {"cached_tokens": self.cached_tokens}}

    async def raw(self, request: httpx.Request) -> httpx.Response | None:
        """A scripted stream, answered directly (ASGI holds a body back until it is done)."""
        if self.stream_for is None or not request.url.path.endswith("/chat/completions"):
            return None
        body = json.loads(request.content)
        if not body.get("stream"):
            return None
        if self.api_key and request.headers.get("authorization") != f"Bearer {self.api_key}":
            return httpx.Response(401, json={"error": "unauthorized"}, request=request)
        self.last_model, self.last_body = body.get("model"), body
        self.seen.append(body)
        if self.sleeping:
            self.ledger.violations.append(f"{self.name} got a request while asleep")
            return httpx.Response(500, json={"error": "asleep"}, request=request)
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=_Scripted(self, self.stream_for(body)),
            request=request,
        )


class _Scripted(httpx.AsyncByteStream):
    """A stream of ready-made events that can stall (see ``FakeVLLM.gate``)."""

    def __init__(self, fake: "FakeVLLM", events: list[bytes]) -> None:
        self._fake, self._events = fake, events

    async def __aiter__(self) -> AsyncIterator[bytes]:
        fake = self._fake
        fake.active += 1  # the request counts as running until the last event went out
        try:
            for n, event in enumerate(self._events):
                if fake.gate is not None and n == fake.gate[1]:
                    await fake.gate[0].wait()
                yield event
            fake.served += 1
        finally:
            fake.active -= 1


class Dispatch(httpx.AsyncBaseTransport):
    """Routes ``http://127.0.0.1:<port>`` to the fake container that owns that port.

    Ports in ``down`` (and ports nobody owns) refuse the connection, like a stopped container.
    """

    def __init__(
        self,
        apps_by_port: dict[int, FastAPI],
        raw_by_port: dict[int, Callable[[httpx.Request], Awaitable[httpx.Response | None]]]
        | None = None,
    ) -> None:
        self._transports = {p: httpx.ASGITransport(app=a) for p, a in apps_by_port.items()}
        self._raw = raw_by_port or {}
        self._hosts: dict[str, httpx.ASGITransport] = {}
        self.down: set[int] = set()
        self.silent: set[int] = set()  # these take /is_sleeping and never answer: it times out
        self.pool_full: set[int] = set()  # calls to these never leave: no free connection
        self.seen: list[int] = []  # ports that were called directly (not through a tunnel)

    def add_host(self, host: str, app: FastAPI) -> None:
        """Serve ``https://<host>/...`` from ``app`` (a fake agent)."""
        self._hosts[host] = httpx.ASGITransport(app=app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host in self._hosts:
            return await self._hosts[request.url.host].handle_async_request(request)
        port = request.url.port
        if port is not None:
            self.seen.append(port)
        if port is None or port in self.down or port not in self._transports:
            raise httpx.ConnectError("connection refused", request=request)
        if port in self.pool_full:
            raise httpx.PoolTimeout("no free connection", request=request)
        if port in self.silent and request.url.path == "/is_sleeping":
            raise httpx.ReadTimeout("timed out", request=request)
        if port in self._raw and (answer := await self._raw[port](request)) is not None:
            return answer
        return await self._transports[port].handle_async_request(request)


class FakeAgent:
    """A Wakeful agent for one server: keeps containers in memory and drives the fake vLLMs.

    Stopping a container makes its port refuse connections; starting or restarting it brings
    back a *fresh* (awake) container, like the real thing.
    """

    def __init__(
        self,
        dispatch: "Dispatch",
        ledger: Ledger,
        fakes: dict[str, FakeVLLM],
        ports: dict[str, int],
        token: str,
    ) -> None:
        self.dispatch, self.ledger, self.fakes, self.ports, self.token = (
            dispatch,
            ledger,
            fakes,
            ports,
            token,
        )
        self.containers: dict[str, dict[str, Any]] = {}
        self.created: list[dict[str, Any]] = []
        self.log_text: str | None = None  # what the containers' logs say (default: a filler line)
        self.foreign: list[
            dict[str, Any]
        ] = []  # containers someone else started: name, image, ports
        self.listening: list[int] = []  # ports used by programs that are not containers
        self.previewed: dict[str, Any] | None = None  # the last spec sent to /containers/preview
        self.recreated: list[dict[str, Any]] = []  # what each recreate asked to change
        self.recreate_fails = False  # the new container cannot start (the old one comes back)
        self.secrets: dict[
            str, dict[str, str]
        ] = {}  # per container: its key and token (agent-side)
        self.calls: list[tuple[str, str]] = []
        # What "Verify this server" sees; tests change these to break something.
        self.host_facts: dict[str, Any] = {
            "gpus": [
                {
                    "index": 0,
                    "name": "Fake GPU",
                    "memory_used_mb": 1000,
                    "memory_total_mb": 16000,
                    "utilization_pct": 4,
                    "temperature_c": 40,
                }
            ],
            "gpu_error": None,
            "ram_total_mb": 64000,
            "ram_available_mb": 20000,
            "swap_total_mb": 26000,
            "swap_used_mb": 11000,
            "disk_total_gb": 900.0,
            "disk_free_gb": 400.0,
            "disk_path": "/root/.cache",
            "cpu_count": 16,
            "load_1m": 0.5,
        }
        self.system_facts: dict[str, Any] | None = {  # None: an agent from before /system
            "os_name": "Ubuntu 24.04.1 LTS",
            "kernel": "6.8.0-48-generic",
            "docker_version": "27.3.1",
            "docker_runtimes": ["runc", "nvidia"],
            "driver_version": "570.133.20",
            "cuda_version": "12.8",
            "image_present": True,
            "hub_reachable": True,
        }
        self.app = self._build()

    def seed(self, name: str, port: int, gpus: list[int]) -> None:
        """A container that already exists (running)."""
        self.containers[name] = self._record(name, port, gpus, running=True)

    @staticmethod
    def _record(name: str, port: int, gpus: list[int], *, running: bool) -> dict[str, Any]:
        return {
            "name": name,
            "state": "running" if running else "exited",
            "running": running,
            "status": "Up 3 hours" if running else "Exited (0) 1 minute ago",
            "image": "vllm/vllm-openai:v0.10.1",
            "port": port,
            "gpus": gpus,
            "model": "org/model",
            "restart_policy": "unless-stopped",
            "exit_code": None if running else 0,
            "oom_killed": False,
            "created_at": "2026-11-17T00:00:00Z",
            "started_at": "2026-11-17T00:00:01Z" if running else None,
        }

    def _fake_on(self, port: int) -> FakeVLLM | None:
        for name, p in self.ports.items():
            if p == port:
                return self.fakes.get(name)
        return None

    def _set_running(self, name: str, *, running: bool, fresh: bool = False) -> dict[str, Any]:
        container = self.containers[name]
        container.update(
            running=running,
            state="running" if running else "exited",
            exit_code=None if running else 0,
        )
        port, fake = container["port"], self._fake_on(container["port"])
        if not running:
            self.dispatch.down.add(port)
            if fake is not None:
                self.ledger.sleep(fake.name)
        else:
            self.dispatch.down.discard(port)
            if fake is not None and fresh:
                fake.sleeping = False  # a restarted vLLM starts awake
                self.ledger.awake.add(fake.name)
        return container

    def _build(self) -> FastAPI:
        app = FastAPI()

        @app.middleware("http")
        async def require_token(request: Request, call_next: Any) -> Response:
            if request.headers.get("authorization") != f"Bearer {self.token}":
                return JSONResponse({"detail": "wrong or missing token"}, status_code=401)
            response: Response = await call_next(request)
            return response

        def get(name: str) -> dict[str, Any]:
            if name not in self.containers:
                raise HTTPException(404, f"no container called '{name}' is managed by this agent")
            return self.containers[name]

        @app.get("/host")
        async def host() -> dict[str, Any]:
            return self.host_facts

        @app.get("/system")
        async def system(request: Request) -> dict[str, Any]:
            if self.system_facts is None:
                raise HTTPException(404, "Not Found")
            asked = request.query_params.get("image")
            return {
                **self.system_facts,
                "image_present": None if asked is None else self.system_facts["image_present"],
            }

        @app.get("/preflight")
        async def preflight() -> dict[str, Any]:
            ours = [
                {
                    "name": c["name"],
                    "image": c["image"],
                    "running": c["running"],
                    "ports": [c["port"]],
                    "managed": True,
                }
                for c in self.containers.values()
            ]
            others = [
                {
                    "name": f["name"],
                    "image": f["image"],
                    "running": True,
                    "ports": f["ports"],
                    "managed": False,
                }
                for f in self.foreign
            ]
            ports = {p for c in ours + others if c["running"] for p in c["ports"]}
            return {
                "listening_ports": sorted(ports | set(self.listening)),
                "containers": ours + others,
            }

        @app.post("/containers/preview")
        async def preview(request: Request) -> dict[str, str]:
            spec = await request.json()
            self.previewed = spec
            return {"command": f"docker run -d \\\n  --name {spec['name']}"}

        @app.get("/containers")
        async def list_containers() -> list[dict[str, Any]]:
            return sorted(self.containers.values(), key=lambda c: c["name"])

        @app.post("/containers", status_code=201)
        async def create(request: Request) -> dict[str, Any]:
            body = await request.json()
            if body["name"] in self.containers:
                raise HTTPException(409, f"a container called '{body['name']}' already exists")
            if body["image"].startswith("evil/"):
                raise HTTPException(422, "image: only these repositories are allowed here")
            self.created.append(body)
            for secret in ("api_key", "hf_token"):
                if body.get(secret):
                    self.secrets.setdefault(body["name"], {})[secret] = body[secret]
            self.containers[body["name"]] = self._record(
                body["name"], body["port"], sorted(body["gpus"]), running=True
            )
            return self.containers[body["name"]]

        @app.get("/containers/{name}")
        async def one(name: str) -> dict[str, Any]:
            return get(name)

        @app.get("/containers/{name}/settings")
        async def settings(name: str) -> dict[str, Any]:
            container = get(name)
            made = next((c for c in self.created if c["name"] == name), {})
            secrets = self.secrets.get(name, {})
            return {
                "name": name,
                "model": container["model"],
                "image": container["image"],
                "port": container["port"],
                "gpus": container["gpus"],
                "cache_dir": made.get("cache_dir", "/root/.cache/huggingface"),
                "has_api_key": "api_key" in secrets,
                "has_hf_token": "hf_token" in secrets,
                "max_model_len": made.get("max_model_len", 8192),
                "max_num_seqs": made.get("max_num_seqs", 16),
                "memory_share": made.get("memory_share", 0.9),
                "allow_long_context": made.get("allow_long_context", False),
                "tool_calling": made.get("tool_calling", False),
                "tool_parser": made.get("tool_parser", "openai"),
                "auto_restart": True,
                "extra_args": made.get("extra_args", ""),
                "memory_gb": None,
                "cpus": None,
            }

        @app.post("/containers/{name}/recreate/preview")
        async def preview_recreate(name: str, request: Request) -> dict[str, str]:
            get(name)
            self.previewed = await request.json()
            return {"command": f"docker run -d \\\n  --name {name} \\\n  (changed)"}

        @app.post("/containers/{name}/recreate")
        async def recreate(name: str, request: Request) -> dict[str, Any]:
            container = get(name)
            changes = await request.json()
            if str(changes.get("image", "")).startswith("evil/"):
                raise HTTPException(422, "image: only these repositories are allowed here")
            self.calls.append(("recreate", name))
            self.recreated.append(changes)
            self._set_running(name, running=False)  # the old one is stopped first
            if self.recreate_fails:
                self._set_running(name, running=True)  # and put back
                raise HTTPException(502, "docker run failed: no such device")
            for field in ("api_key", "hf_token"):
                if field in changes:
                    if changes[field] is None:
                        self.secrets.get(name, {}).pop(field, None)
                    else:
                        self.secrets.setdefault(name, {})[field] = changes[field]
            if "image" in changes:
                container["image"] = changes["image"]
            made = next((c for c in self.created if c["name"] == name), None)
            if made is not None:
                made.update({k: v for k, v in changes.items() if k not in ("api_key", "hf_token")})
            return self._set_running(name, running=True, fresh=True)

        @app.post("/containers/{name}/{verb}")
        async def act(name: str, verb: str) -> dict[str, Any]:
            get(name)
            self.calls.append((verb, name))
            if verb == "stop":
                return self._set_running(name, running=False)
            return self._set_running(name, running=True, fresh=verb in {"start", "restart"})

        @app.delete("/containers/{name}", status_code=204)
        async def remove(name: str) -> Response:
            get(name)
            self.calls.append(("remove", name))
            self._set_running(name, running=False)
            del self.containers[name]
            return Response(status_code=204)

        @app.get("/containers/{name}/logs")
        async def logs(name: str, tail: int = 200) -> dict[str, Any]:
            get(name)
            text = self.log_text if self.log_text is not None else f"last {tail} lines\n"
            return {"name": name, "text": text, "truncated": False}

        return app
