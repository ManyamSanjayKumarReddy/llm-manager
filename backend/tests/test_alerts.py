"""Alerts: a model or an agent that stays down is reported once, and again when it is back."""

from datetime import UTC, datetime

from llm_manager.db.models import Server
from llm_manager.engine import Manager
from llm_manager.services.alerts import AlertWatcher
from llm_manager.services.tunnel import Hub, TunnelInfo
from tests.conftest import PORTS, Stack, StackFactory

MODEL = "b"
SERVER = "this-server"


class FakeHub(Hub):
    """Says whether the agent is connected, as the test decides."""

    def __init__(self) -> None:
        super().__init__()
        self.up = True

    def info(self, name: str) -> TunnelInfo:
        return TunnelInfo(connected=self.up, agent_version="1", connected_since=None)


class Rig:
    """A watcher with a clock and a webhook the test controls."""

    def __init__(self, stack: Stack) -> None:
        self.stack = stack
        self.hub = FakeHub()
        self.now = 1000.0
        self.posted: list[dict[str, object]] = []
        self.watcher = AlertWatcher(
            stack.container.manager, self.hub, self._deliver, lambda: self.now
        )

    async def _deliver(self, url: str, payload: dict[str, object]) -> None:
        self.posted.append({"url": url, **payload})

    async def after(self, minutes: float) -> None:
        self.now += minutes * 60
        await self.watcher.check()

    @property
    def manager(self) -> Manager:
        return self.stack.container.manager

    def kinds(self) -> list[str]:
        return [e.kind for e in self.manager.events if e.kind.startswith("alert_")]


async def rig(make_stack: StackFactory, **options: object) -> Rig:
    stack = await make_stack(alert_after_minutes=5, **options)
    await Server.filter(name=SERVER).update(
        tunnel_token_hash="f" * 64, tunnel_last_seen=datetime.now(UTC)
    )
    return Rig(stack)


async def crash(r: Rig) -> None:
    r.stack.dispatch.down.add(PORTS[MODEL])
    await r.manager.refresh(MODEL)
    assert r.manager.models[MODEL].state.value == "down"


async def test_a_model_down_for_long_enough_is_alerted_once_and_again_when_it_is_back(
    make_stack: StackFactory,
) -> None:
    r = await rig(make_stack, alert_webhook_url="https://hooks.example/x")
    await crash(r)
    await r.after(0)
    await r.after(4)
    assert r.kinds() == []  # not yet
    await r.after(2)
    await r.after(10)
    assert r.kinds() == ["alert_model_down"]  # once, however long it lasts
    assert r.posted[0]["kind"] == "model_down"
    assert r.posted[0]["url"] == "https://hooks.example/x"
    assert "'b'" in str(r.posted[0]["text"])

    r.stack.dispatch.down.discard(PORTS[MODEL])
    await r.manager.refresh(MODEL)
    await r.after(1)
    assert r.kinds() == ["alert_model_down", "alert_model_recovered"]
    assert len(r.posted) == 2


async def test_no_webhook_means_the_alert_is_only_in_the_history(make_stack: StackFactory) -> None:
    r = await rig(make_stack)
    await crash(r)
    await r.after(0)
    await r.after(6)
    assert r.kinds() == ["alert_model_down"]
    assert r.posted == []


async def test_a_disconnected_agent_is_alerted_and_its_models_are_not(
    make_stack: StackFactory,
) -> None:
    r = await rig(make_stack)
    await crash(r)
    r.hub.up = False
    await r.after(0)
    await r.after(6)
    assert r.kinds() == ["alert_agent_offline"]  # the model looks down only because of the agent
    r.hub.up = True
    await r.after(1)
    assert "alert_agent_recovered" in r.kinds()


async def test_alerts_can_be_switched_off(make_stack: StackFactory) -> None:
    r = await rig(make_stack, alerts_enabled=False, alert_webhook_url="https://hooks.example/x")
    await crash(r)
    await r.after(0)
    await r.after(30)
    assert r.kinds() == []
    assert r.posted == []


async def test_a_container_a_person_stopped_is_not_a_down_model(make_stack: StackFactory) -> None:
    r = await rig(make_stack)
    await crash(r)
    r.manager.hold(MODEL, True)
    await r.after(0)
    await r.after(30)
    assert r.kinds() == []


async def test_a_failing_webhook_is_noted_and_does_not_stop_the_watcher(
    make_stack: StackFactory,
) -> None:
    r = await rig(make_stack, alert_webhook_url="https://hooks.example/x")

    async def broken(url: str, payload: dict[str, object]) -> None:
        raise OSError("no route")

    r.watcher = AlertWatcher(r.manager, r.hub, broken, lambda: r.now)
    await crash(r)
    await r.after(0)
    await r.after(6)
    assert r.kinds() == ["alert_model_down", "alert_delivery_failed"]
