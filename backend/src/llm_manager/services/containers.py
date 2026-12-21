"""Controlling the vLLM containers on a server through its agent.

The rules that keep the scheduler and the containers consistent:

* A container that backs a registered model is only stopped, restarted or removed while that
  model is quiet (no request running or waiting, not in the middle of waking or sleeping).
* After any change the scheduler looks at the container at once, so the dashboard and the next
  request see the truth.
* Removing a container that backs a model also removes the model, but only when the caller says
  so explicitly (the dashboard asks the admin to confirm).
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from llm_manager.core.errors import (
    DomainError,
    InvalidInputError,
    NotFoundError,
    UnavailableError,
)
from llm_manager.core.models_config import ModelSpec
from llm_manager.db.models import ManagedModel, Server
from llm_manager.engine import Diagnosis, Manager, State
from llm_manager.schemas.containers import (
    OPENAI_PARSER_PROBLEM,
    CommandPreview,
    ContainerCreate,
    ContainerOut,
    ContainerRecreate,
    ContainerSettings,
    HostOut,
    LogsOut,
    PreflightFinding,
    PreflightOut,
    openai_parser_missing,
)
from llm_manager.schemas.models import ModelCreate, ModelUpdate
from llm_manager.schemas.verify import SystemOut
from llm_manager.services.agents import AgentClient
from llm_manager.services.audit import AuditService
from llm_manager.services.logreason import failure_reason, last_line
from llm_manager.services.models import ModelService
from llm_manager.services.preflight import evaluate
from llm_manager.services.servers import ServerService

log = logging.getLogger(__name__)

_LOG_LINES = 120
_STARTING_LIMIT_S = 30 * 60  # loading a big model can take long, but not forever
_GONE_STATES = {"exited", "dead", "created", "removing"}


def _seconds_since(stamp: str | None) -> float | None:
    """How long ago an agent timestamp (docker's RFC 3339, up to nanoseconds) was."""
    if not stamp:
        return None
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds()


def _url_port(url: str) -> int | None:
    try:
        return urlsplit(url).port
    except ValueError:
        return None


class ContainerService:
    """Lists, creates, changes and removes containers on servers that have an agent."""

    def __init__(
        self,
        manager: Manager,
        models: ModelService,
        audit: AuditService,
        http: httpx.AsyncClient,
    ) -> None:
        self._manager = manager
        self._models = models
        self._audit = audit
        self._http = http

    async def _agent(self, server_name: str) -> tuple[Server, AgentClient]:
        server = await ServerService.get(server_name)
        return server, AgentClient(self._http, server)

    @staticmethod
    async def _backing_model(
        server: Server, container: str, port: int | None
    ) -> ManagedModel | None:
        """The model that runs in this container: linked by name, else by an explicit URL port."""
        linked = await ManagedModel.get_or_none(server=server, container_name=container)
        if linked is not None:
            return linked
        if port is None:
            return None
        for row in await ManagedModel.filter(server=server, container_name=None):
            if _url_port(row.url) == port:
                return row
        return None

    def _out(self, raw: dict[str, Any], model: ManagedModel | None) -> ContainerOut:
        runtime = self._manager.models.get(model.name) if model else None
        return ContainerOut(
            **raw,
            registered_as=model.name if model else None,
            model_state=runtime.shown_state if runtime else None,
            model_detail=runtime.detail if runtime and runtime.state is State.DOWN else None,
        )

    async def diagnose(self, spec: ModelSpec) -> Diagnosis | None:
        """Why a model's container does not answer: still loading, or not working (and why).

        Needs the container linked to the model and an agent on its server; otherwise there is
        nothing to add to "down".
        """
        if spec.container is None:
            return None
        try:
            _, agent = await self._agent(spec.server)
            info: dict[str, Any] = await agent.call("GET", f"/containers/{spec.container}")
        except NotFoundError:
            return Diagnosis(
                starting=False,
                detail=f"the container '{spec.container}' no longer exists on {spec.server}",
            )
        except DomainError:
            return None  # the agent cannot be reached: it cannot be asked
        if info.get("waiting_for_turn"):
            return Diagnosis(
                starting=True,
                detail="waiting for its turn: the server has just started, and models on one GPU "
                "load one after the other",
            )
        state = str(info.get("state", ""))
        text = ""
        try:
            tail = await agent.call(
                "GET", f"/containers/{spec.container}/logs", params={"tail": _LOG_LINES}
            )
            text = str(tail.get("text", "")) if tail else ""
        except DomainError:
            pass
        running = state == "running"
        reason = failure_reason(text, fallback=not running)
        if info.get("oom_killed"):
            return Diagnosis(
                starting=False,
                detail="The container was killed for using more memory than its limit: raise "
                "the container's memory limit.",
            )
        if state in _GONE_STATES or state == "restarting":
            code = info.get("exit_code")
            if state == "created":
                lead = "The container was created but never started"
            elif state == "restarting":
                lead = "The container keeps crashing and restarting"
            else:
                lead = "The container stopped" + (
                    f" (exit code {code})" if code is not None else ""
                )
            return Diagnosis(starting=False, detail=f"{lead}. {reason}" if reason else f"{lead}.")
        if state == "running":
            if reason:  # still "running" but vLLM already reported why it cannot work
                return Diagnosis(starting=False, detail=reason)
            age = _seconds_since(info.get("started_at"))
            line = last_line(text)
            if age is not None and age > _STARTING_LIMIT_S:
                return Diagnosis(
                    starting=False,
                    detail="The container is running but vLLM does not answer"
                    + (f". Last log line: {line}" if line else ""),
                )
            return Diagnosis(starting=True, detail=f"loading: {line}" if line else "loading")
        return None

    async def list(self, server_name: str) -> list[ContainerOut]:
        """Every container the agent manages, with the model registered for each."""
        server, agent = await self._agent(server_name)
        raw: list[dict[str, Any]] = await agent.call("GET", "/containers")
        return [
            self._out(item, await self._backing_model(server, item["name"], item.get("port")))
            for item in raw
        ]

    async def host(self, server_name: str) -> HostOut:
        """GPU, memory and disk figures of the server."""
        _, agent = await self._agent(server_name)
        return HostOut.model_validate(await agent.call("GET", "/host"))

    async def system(self, server_name: str, image: str) -> SystemOut | None:
        """What the server's software is (None: its agent is too old to say)."""
        _, agent = await self._agent(server_name)
        try:
            try:
                raw = await agent.call("GET", "/system", params={"image": image})
            except InvalidInputError:  # this agent does not allow that image: ask without it
                raw = await agent.call("GET", "/system")
        except NotFoundError:
            return None
        return SystemOut.model_validate(raw)

    async def logs(self, server_name: str, container: str, tail: int) -> LogsOut:
        """The last lines a container printed."""
        _, agent = await self._agent(server_name)
        return LogsOut.model_validate(
            await agent.call("GET", f"/containers/{container}/logs", params={"tail": tail})
        )

    @staticmethod
    def _payload(body: ContainerCreate) -> dict[str, Any]:
        """What the agent is sent: the container's settings, with the secrets in the clear."""
        payload = body.model_dump(exclude={"register_as"}, exclude_none=True)
        for secret in ("api_key", "hf_token"):
            if secret in payload:
                payload[secret] = payload[secret].get_secret_value()
        return payload

    async def preview(self, server_name: str, body: ContainerCreate) -> CommandPreview:
        """The docker run command these settings would create (secrets hidden). Creates nothing."""
        _, agent = await self._agent(server_name)
        raw = await agent.call("POST", "/containers/preview", json=self._payload(body))
        return CommandPreview(**raw)

    async def preflight(
        self,
        server_name: str,
        *,
        port: int,
        name: str | None,
        gpus: Sequence[int],
        memory_share: float,
    ) -> PreflightOut:
        """Before creating a container: is the port free, the name unused, is there GPU memory?"""
        server, agent = await self._agent(server_name)
        try:
            seen = await agent.call("GET", "/preflight")
        except NotFoundError:  # an agent from before this check existed
            finding = PreflightFinding(
                level="warning",
                code="agent",
                message="This server's agent is too old to check ports. Update the agent to "
                "turn the check on.",
            )
            return PreflightOut(checked=False, ok=True, findings=[finding])
        try:
            host = await agent.call("GET", "/host")
        except DomainError:
            host = None  # ports and names can still be checked
        model_ports = {
            found: row.name
            for row in await ManagedModel.filter(server=server)
            if (found := _url_port(row.url)) is not None
        }
        return evaluate(
            port=port,
            name=name,
            gpus=list(gpus),
            memory_share=memory_share,
            preflight=seen,
            host=host,
            model_ports=model_ports,
        )

    async def create(
        self, server_name: str, body: ContainerCreate, *, actor: str, ip: str | None
    ) -> ContainerOut:
        """Create a container; with ``register_as`` also register it as a model."""
        server, agent = await self._agent(server_name)
        if max(body.gpus) >= server.gpu_count:
            raise InvalidInputError(
                f"{server_name} has {server.gpu_count} GPU(s), numbered 0 to {server.gpu_count - 1}"
            )
        if body.register_as is not None:
            await self._models.ensure_name_free(body.register_as.name, body.register_as.served_name)
        # A model awake on these GPUs would make the new container run out of memory while it loads.
        await self._manager.make_room(server_name, body.gpus, action="create this container")
        raw = await agent.call(
            "POST", "/containers", json=self._payload(body), change=True, long=True
        )
        await self._audit.record(
            actor,
            "container.create",
            target=f"{server_name}/{body.name}",
            ip=ip,
            detail=f"{body.image} on GPU {sorted(body.gpus)}, port {body.port}",
        )
        model: ManagedModel | None = None
        if body.register_as is not None:
            reg = body.register_as
            model = await self._models.create(
                ModelCreate(
                    name=reg.name,
                    server=server_name,
                    url=reg.url,
                    served_name=reg.served_name,
                    gpus=frozenset(body.gpus),
                    idle_minutes=reg.idle_minutes,
                    priority=reg.priority,
                    backend_api_key=body.api_key,
                    container=body.name,
                ),
                actor=actor,
                ip=ip,
            )
            runtime = self._manager.models.get(model.name)
            if runtime is not None and runtime.state is State.DOWN:  # not answering yet: loading
                self._manager.begin_loading(model.name)
        return self._out(raw, model)

    @staticmethod
    def _recreate_payload(body: ContainerRecreate) -> dict[str, Any]:
        """What the agent is sent: only the fields set (nulls included), secrets in the clear."""
        payload = body.model_dump(exclude_unset=True)
        for secret in ("api_key", "hf_token"):
            if payload.get(secret) is not None:
                payload[secret] = payload[secret].get_secret_value()
        return payload

    async def settings(self, server_name: str, container: str) -> ContainerSettings:
        """What a container was created with (read back by the agent; no key or token)."""
        _, agent = await self._agent(server_name)
        return ContainerSettings.model_validate(
            await agent.call("GET", f"/containers/{container}/settings")
        )

    async def preview_recreate(
        self, server_name: str, container: str, body: ContainerRecreate
    ) -> CommandPreview:
        """The command the recreated container would be made with. Nothing is touched."""
        _, agent = await self._agent(server_name)
        await self._check_parser(agent, container, body)
        raw = await agent.call(
            "POST", f"/containers/{container}/recreate/preview", json=self._recreate_payload(body)
        )
        return CommandPreview(**raw)

    @staticmethod
    async def _check_parser(agent: AgentClient, container: str, body: ContainerRecreate) -> None:
        """Refuse tool calling with the 'openai' parser on an image from before 0.10.2."""
        current = await agent.call("GET", f"/containers/{container}/settings")
        merged = {**current, **body.model_dump(exclude_unset=True)}
        if openai_parser_missing(
            str(merged["image"]), bool(merged["tool_calling"]), str(merged["tool_parser"])
        ):
            raise InvalidInputError(OPENAI_PARSER_PROBLEM)

    async def recreate(
        self,
        server_name: str,
        container: str,
        body: ContainerRecreate,
        *,
        actor: str,
        ip: str | None,
    ) -> ContainerOut:
        """Replace a container by one with changed settings (refused while its model is busy).

        The model stays registered, and a new API key is stored for it too. If the new container
        cannot start, the old one is put back.
        """
        if not body.model_fields_set:
            raise InvalidInputError("nothing to change")
        server, agent = await self._agent(server_name)
        current: dict[str, Any] = await agent.call("GET", f"/containers/{container}")
        await self._check_parser(agent, container, body)
        model = await self._backing_model(server, container, current.get("port"))
        if model is not None:
            self._manager.require_quiet(model.name, "recreate its container")
        gpus = current.get("gpus") or (sorted(model.gpus) if model is not None else [])
        # A model awake on its GPUs would make the new container run out of memory while it loads.
        await self._manager.make_room(
            server_name,
            [int(g) for g in gpus],
            action=f"recreate {container}",
            keep=model.name if model is not None else None,
        )
        if model is not None and model.name in self._manager.models:
            self._manager.begin_loading(model.name)
        try:
            raw: dict[str, Any] = await agent.call(
                "POST",
                f"/containers/{container}/recreate",
                json=self._recreate_payload(body),
                change=True,
                long=True,
            )
        except BaseException:
            if model is not None:
                self._manager.end_loading(model.name)
            raise
        # The names of what changed, never the values: some are secrets.
        await self._audit.record(
            actor,
            "container.recreate",
            target=f"{server_name}/{container}",
            ip=ip,
            detail=", ".join(sorted(body.model_fields_set)),
        )
        if model is not None:
            if "api_key" in body.model_fields_set:  # Wakeful must call it with the new key
                await self._models.update(
                    model.name,
                    ModelUpdate(backend_api_key=body.api_key)
                    if body.api_key is not None
                    else ModelUpdate(clear=["backend_api_key"]),
                    actor=actor,
                    ip=ip,
                )
            if model.stopped_by_admin:
                await ManagedModel.filter(id=model.id).update(stopped_by_admin=False)
            self._manager.hold(model.name, False)
            self._manager.fresh(model.name)  # a new container: nothing old runs in it
            await self._manager.refresh(model.name)
        return self._out(raw, model)

    async def _change(
        self,
        server_name: str,
        container: str,
        verb: str,
        *,
        actor: str,
        ip: str | None,
    ) -> ContainerOut:
        server, agent = await self._agent(server_name)
        current: dict[str, Any] = await agent.call("GET", f"/containers/{container}")
        model = await self._backing_model(server, container, current.get("port"))
        if model is not None and verb in {"stop", "restart"}:
            self._manager.require_quiet(model.name, verb)
        loads = verb in {"start", "restart"}
        if loads:  # a model awake on its GPUs would make it run out of memory while it loads
            gpus = current.get("gpus") or (sorted(model.gpus) if model is not None else [])
            await self._manager.make_room(
                server_name,
                [int(g) for g in gpus],
                action=f"{verb} {container}",
                keep=model.name if model is not None else None,
            )
            if model is not None and model.name in self._manager.models:
                self._manager.begin_loading(model.name)
        try:
            raw: dict[str, Any] = await agent.call(
                "POST", f"/containers/{container}/{verb}", change=True
            )
        except BaseException:
            if loads and model is not None:
                self._manager.end_loading(model.name)
            raise
        await self._audit.record(
            actor, f"container.{verb}", target=f"{server_name}/{container}", ip=ip
        )
        if model is not None:
            # A person stopping a container is not a crash: it must not be brought back by itself.
            # Remembered in the database, so it also holds after Wakeful restarts or fails over.
            stopped = verb == "stop"
            if model.stopped_by_admin != stopped:
                await ManagedModel.filter(id=model.id).update(stopped_by_admin=stopped)
            self._manager.hold(model.name, stopped)
            if not stopped:
                self._manager.fresh(model.name)  # (re)started: nothing old runs in it
            await self._manager.refresh(model.name)
        return self._out(raw, model)

    async def restart_for_model(self, spec: ModelSpec) -> bool:
        """Restart a crashed model's container by itself (the scheduler's auto-recovery).

        Returns False when nothing was tried because its agent is not connected.
        """
        if spec.container is None:
            return False
        try:
            _, agent = await self._agent(spec.server)
            await agent.call("POST", f"/containers/{spec.container}/restart", change=True)
        except (UnavailableError, InvalidInputError):
            return False  # no agent, or it is not connected: no attempt is used up
        return True

    async def start(
        self, server_name: str, container: str, *, actor: str, ip: str | None
    ) -> ContainerOut:
        """Start a stopped container."""
        return await self._change(server_name, container, "start", actor=actor, ip=ip)

    async def stop(
        self, server_name: str, container: str, *, actor: str, ip: str | None
    ) -> ContainerOut:
        """Stop a container (refused while its model is busy)."""
        return await self._change(server_name, container, "stop", actor=actor, ip=ip)

    async def restart(
        self, server_name: str, container: str, *, actor: str, ip: str | None
    ) -> ContainerOut:
        """Restart a container (refused while its model is busy)."""
        return await self._change(server_name, container, "restart", actor=actor, ip=ip)

    async def remove(
        self,
        server_name: str,
        container: str,
        *,
        remove_model: bool,
        actor: str,
        ip: str | None,
    ) -> None:
        """Delete a container. If a model is registered for it, ``remove_model`` must be true."""
        server, agent = await self._agent(server_name)
        current: dict[str, Any] = await agent.call("GET", f"/containers/{container}")
        model = await self._backing_model(server, container, current.get("port"))
        if model is not None:
            if not remove_model:
                raise InvalidInputError(
                    f"{container} runs the registered model '{model.name}': removing the "
                    "container also removes that model, so confirm to continue"
                )
            self._manager.require_quiet(model.name, "remove its container")
            if self._manager.models[model.name].state is not State.DOWN:  # nothing to sleep
                await self._manager.sleep_now(model.name)  # an awake model cannot be unregistered
            # The model goes first: nothing can be routed to a container that is being deleted.
            await self._models.remove(model.name, actor=actor, ip=ip)
        await agent.call("DELETE", f"/containers/{container}", change=True)
        detail = f"and its model '{model.name}'" if model is not None else None
        await self._audit.record(
            actor, "container.remove", target=f"{server_name}/{container}", ip=ip, detail=detail
        )
