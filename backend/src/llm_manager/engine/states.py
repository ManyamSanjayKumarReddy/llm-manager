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
class GpuTime:
    """GPU time of one model since it was last collected, in seconds."""

    awake: float = 0.0  # holding its GPUs (see HOLDS_GPU)
    busy: float = 0.0  # ... of that, with at least one request running
    gpu: float = 0.0  # ``awake`` times the number of GPUs
    busy_gpu: float = 0.0  # ``busy`` times the number of GPUs
    since: float = field(default_factory=time.monotonic)  # counted up to here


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
    reprobing: bool = False  # someone is already asking the container whether it is (still) there
    silent: bool = False  # the last failed check was taken and not answered in time
    # The last failed check never left Wakeful (all its connections were in use): it says nothing
    # about the container, so it must not mark the model down (2026-12-21).
    unchecked: bool = False
    # While it leaves checks unanswered with requests on it: when it last got something done
    # (None: it answers), the engine's token total read then, and when a request last finished.
    progress_at: float | None = None
    tokens_seen: float | None = None
    finished_at: float = float("-inf")
    # Set when it is marked down as hung: the requests waiting on it end with an error.
    hung_event: asyncio.Event = field(default_factory=asyncio.Event)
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
    # Its container was just (re)started by Wakeful and is loading until then, unless it answers
    # or its agent says it failed first. Models sharing its GPU stay asleep meanwhile: vLLM
    # measures free GPU memory while it loads, so an awake neighbour makes it run out.
    loading_until: float = float("-inf")
    # Marked WAKING, but the models in its way are still being put to sleep: the GPUs are theirs.
    awaiting_gpu: bool = False
    # Do vLLM's token counters move while this model works? Learned just before a stop, when it
    # is certainly busy; None until then. Without it the engine cannot be proven idle.
    counters_work: bool | None = None
    # Requests stopped for a more important model before their answer began (see the proxy).
    held_now: int = 0  # waiting right now to be run again
    resumed: int = 0  # run again afterwards (statistics)
    # vLLM's prefix cache since its container started: prompt tokens looked up, and found there
    # (read from its /metrics now and then; None until read, or if vLLM does not report them).
    cache_queried: int | None = None
    cache_hits: int | None = None
    cache_read_at: float = float("-inf")
    cache_reading: bool = False
    cache_moved: bool = True  # it may have served since the last reading: read once more
    # Its answers say how many prompt tokens were cached (``--enable-prompt-tokens-details``).
    # vLLM leaves the figure out when it is 0, so this is learned from the first answer that has
    # one; from then on an answer without it counts as 0 cached. Forgotten when the model goes
    # down, as its container may come back without the flag.
    reports_cached: bool = False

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
    gpu_time: GpuTime = field(default_factory=GpuTime)  # keep this field last

    def __setattr__(self, name: str, value: object) -> None:
        """Set an attribute, counting GPU time first when it is about to change."""
        # GPU time depends on these. Counting it here, just before one changes, means no
        # place that changes them can forget to. (Not while the object is still being built.)
        if name in ("state", "inflight", "awaiting_gpu") and "gpu_time" in self.__dict__:
            self.count_gpu_time()
        if name == "state" and value is State.DOWN:
            self.__dict__["reports_cached"] = False
        super().__setattr__(name, value)

    def count_gpu_time(self) -> None:
        """Add the time since the last count, as the model has been all along since then."""
        meter, now = self.gpu_time, time.monotonic()
        elapsed, meter.since = now - meter.since, now
        if self.state not in HOLDS_GPU or self.awaiting_gpu:
            return
        gpus = len(self.spec.gpus)
        meter.awake += elapsed
        meter.gpu += elapsed * gpus
        if self.inflight:
            meter.busy += elapsed
            meter.busy_gpu += elapsed * gpus

    def take_gpu_time(self) -> GpuTime:
        """The GPU time counted up to now; counting starts again from zero."""
        self.count_gpu_time()
        taken = self.gpu_time
        self.gpu_time = GpuTime(since=taken.since)
        return taken

    @property
    def shown_state(self) -> str:
        """The state people see: a container that is still loading is "starting", not "down"."""
        if self.state is State.DOWN and (self.starting or self.loading_until > time.monotonic()):
            return "starting"
        return self.state.value

    @property
    def served_name(self) -> str:
        """The model name vLLM itself expects in request bodies."""
        return self.spec.served_name or self.name
