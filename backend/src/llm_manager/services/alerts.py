"""Raises an alert when a GPU server's agent or a model stays down, and when it is back.

One alert per incident: the clock starts the first time the problem is seen, the alert goes out
once it has lasted ``alert_after_minutes``, and a "back" message follows when it clears. The
watcher keeps no database state, so a restart starts the clocks again (a server that was already
down is then alerted ``alert_after_minutes`` after the restart, never at once).

An alert is written to the history (so the dashboard shows it) and, when the admins set a webhook
address, posted there as JSON. The ``text`` field makes it work with Slack, Teams and similar.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from llm_manager.db.models import Server
from llm_manager.engine import Manager, State
from llm_manager.services.tunnel import Hub
from llm_manager.services.webhook import DestinationRefusedError, post_json

log = logging.getLogger(__name__)

_SWEEP_S = 15.0

Deliver = Callable[[str, dict[str, object]], Awaitable[None]]


@dataclass(frozen=True)
class Incident:
    """What an alert is about, so a "back" message can name the same thing."""

    kind: str  # agent | model
    name: str


class AlertWatcher:
    """Looks at every server and model on each sweep."""

    def __init__(
        self,
        manager: Manager,
        hub: Hub,
        deliver: Deliver | None = None,
        clock: Callable[[], float] = time.monotonic,
        *,
        allow_private: bool = False,
    ) -> None:
        self._manager = manager
        self._hub = hub
        self._allow_private = allow_private
        self._deliver = deliver or self._post_webhook
        self._clock = clock
        self._since: dict[Incident, float] = {}
        self._alerted: set[Incident] = set()

    async def check(self) -> None:
        """Look at every server and model once."""
        config = self._manager.config
        now = self._clock()
        servers = await Server.filter(
            tunnel_token_hash__not_isnull=True, tunnel_last_seen__not_isnull=True
        )
        seen: set[Incident] = set()
        for server in servers:
            connected = self._hub.info(server.name).connected
            incident = Incident("agent", server.name)
            seen.add(incident)
            await self._step(
                incident,
                bad=not connected,
                enabled=config.alerts_enabled,
                minutes=config.alert_after_minutes,
                now=now,
                down=("agent_offline", f"The agent on {server.name} has been offline for "),
                up=("agent_recovered", f"The agent on {server.name} is connected again."),
            )
            if not connected:
                self._pause_models(server.name)  # they look down for that reason alone
                continue
            for name, model in list(self._manager.models.items()):
                if model.spec.server != server.name:
                    continue
                incident = Incident("model", name)
                seen.add(incident)
                # A model that is still loading, or whose container a person stopped, is not down.
                is_down = model.state is State.DOWN and not model.starting and not model.held
                reason = f": {model.detail}" if model.detail else ""
                await self._step(
                    incident,
                    bad=is_down,
                    enabled=config.alerts_enabled,
                    minutes=config.alert_after_minutes,
                    now=now,
                    down=("model_down", f"The model '{name}' has been down for "),
                    up=("model_recovered", f"The model '{name}' is back."),
                    tail=reason,
                )
        for gone in set(self._since) - seen:  # removed: no incident stays open
            self._since.pop(gone, None)
            self._alerted.discard(gone)

    async def _step(
        self,
        incident: Incident,
        *,
        bad: bool,
        enabled: bool,
        minutes: int,
        now: float,
        down: tuple[str, str],
        up: tuple[str, str],
        tail: str = "",
    ) -> None:
        if not bad:
            self._since.pop(incident, None)
            if incident in self._alerted:
                self._alerted.discard(incident)
                if enabled:
                    await self._raise(up[0], up[1], incident)
            return
        since = self._since.setdefault(incident, now)
        if enabled and incident not in self._alerted and now - since >= minutes * 60:
            self._alerted.add(incident)
            lasted = int((now - since) // 60)
            await self._raise(down[0], f"{down[1]}{lasted} minute(s){tail}.", incident)

    def _pause_models(self, server: str) -> None:
        for name, model in self._manager.models.items():
            if model.spec.server == server:
                self._since.pop(Incident("model", name), None)

    async def _raise(self, kind: str, message: str, incident: Incident) -> None:
        model = incident.name if incident.kind == "model" else None
        self._manager.note(f"alert_{kind}", message, model)
        log.warning("alert %s: %s", kind, message)
        url = self._manager.config.alert_webhook_url
        if url is None:
            return
        payload: dict[str, object] = {
            "kind": kind,
            "message": message,
            "subject": incident.name,
            "text": f"Wakeful: {message}",
        }
        try:
            await self._deliver(url, payload)
        except (httpx.HTTPError, OSError, DestinationRefusedError) as error:
            self._manager.note("alert_delivery_failed", f"could not reach the webhook: {error}")

    async def _post_webhook(self, url: str, payload: dict[str, object]) -> None:
        """Send to the address only if it is a public one (see ``webhook``)."""
        await post_json(url, payload, allow_private=self._allow_private)

    async def run(self) -> None:
        """Sweep until cancelled."""
        while True:
            await asyncio.sleep(_SWEEP_S)
            try:
                await self.check()
            except Exception:
                log.exception("alert sweep failed")
