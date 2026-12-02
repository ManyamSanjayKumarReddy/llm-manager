"""Runtime state of one managed model."""

import asyncio
import time
from dataclasses import dataclass, field
from enum import StrEnum

from llm_manager.core.models_config import ModelSpec


class State(StrEnum):
    """Where a model's container is in its wake/sleep cycle."""

    ASLEEP = "asleep"  # weights in CPU RAM, GPU nearly empty
    WAKING = "waking"
    AWAKE = "awake"  # serving requests
    SLEEPING = "sleeping"
    DOWN = "down"  # container unreachable


@dataclass(frozen=True)
class Diagnosis:
    """Why a container does not answer: still loading, or not working (and the reason)."""

    starting: bool
    detail: str


# States in which a model still occupies GPU memory.
HOLDS_GPU = frozenset({State.AWAKE, State.WAKING, State.SLEEPING})


@dataclass
class ModelRuntime:
    """A model's live state plus statistics (statistics reset when the router restarts)."""

    name: str
    spec: ModelSpec
    state: State = State.DOWN
    inflight: int = 0  # requests being served right now
    waiting: int = 0  # requests waiting for this model to become ready
    last_used: float = field(default_factory=time.monotonic)
    aborted_at: float = float("-inf")  # when a request of this model was last cancelled
    # Has this router reached the container before? Until then, work it is doing is not ours.
    reached: bool = False
    # Until then it may be running requests nobody can see or ask about: never put it to sleep.
    unproven_until: float = float("-inf")
    checked_at: float = field(default_factory=time.monotonic)  # last asked: is it still there?
    awake_since: float = field(default_factory=time.monotonic)
    # Set while a higher-priority model has asked for this model's running requests to stop.
    preempt_event: asyncio.Event = field(default_factory=asyncio.Event)
    reprobing: bool = False  # someone is already asking a DOWN model whether it is back
    # Why the container does not answer, when its server's agent could tell: it is still loading
    # (``starting``, shown to people as "starting") or it is not working (the reason).
    starting: bool = False
    detail: str | None = None
    stop_requested: bool = False  # a stop is being prepared or in force for this model
    # Automatic restarts of a crashed container (see Manager._maybe_auto_restart).
    restarts: int = 0  # attempts since the model last ran steadily
    last_restart: float = float("-inf")
    gave_up: bool = False  # the attempts ran out; said once
    restarting: bool = False  # an automatic restart is in progress
    held: bool = False  # a person stopped the container: leave it alone
    # Do vLLM's token counters move while this model works? Learned just before a stop, when it
    # is certainly busy; None until then. Without it the engine cannot be proven idle.
    counters_work: bool | None = None
    # Requests stopped for a more important model before their answer began (see the proxy).
    held_now: int = 0  # waiting right now to be run again
    resumed: int = 0  # run again afterwards (statistics)

    requests: int = 0
    errors: int = 0  # upstream answered >= 400, or was unreachable
    rejected: int = 0  # the router answered 503
    wakes: int = 0
    wake_total_s: float = 0.0
    last_wake_s: float | None = None
    sleeps: int = 0
    waits: int = 0  # requests that had to wait for a wake or a swap
    wait_total_s: float = 0.0
    wait_max_s: float = 0.0

    @property
    def shown_state(self) -> str:
        """The state people see: a container that is still loading is "starting", not "down"."""
        if self.state is State.DOWN and self.starting:
            return "starting"
        return self.state.value

    @property
    def served_name(self) -> str:
        """The model name vLLM itself expects in request bodies."""
        return self.spec.served_name or self.name
