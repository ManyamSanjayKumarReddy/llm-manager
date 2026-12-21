"""Decides which vLLM model is awake, and wakes/sleeps them on demand.

The whole design in six rules:

1. A model is ASLEEP (weights in CPU RAM, GPU almost empty) or AWAKE (serving).
2. Two models that share a GPU are never AWAKE together.
3. A request needs its model AWAKE; if it is not, the request waits while the conflicting
   model(s) are put to sleep and the one it needs is woken.
4. A model is never put to sleep while it has requests running, nor (after a router restart)
   while it might: see ``_keep_awake``.
5. A model that waited gets a turn: after ``min_awake_s`` the awake model stops taking
   new requests so the waiting one can swap in (no starvation).
6. Every state change happens under one lock, so two requests can never put each
   other's model to sleep.
7. Priority decides who goes first when models that share a GPU compete: a waiting model
   with a higher priority makes the awake one stop taking new requests at once, and when
   several models wait the highest priority swaps in first. A lower-priority model never
   interrupts a higher-priority one that is serving (or served within ``priority_hold_s``).
   Equal priorities take turns as in rule 5.
8. Optional (``preempt_after_s``): rule 4 and 7 keep running requests safe, but a request that
   has waited this long for a model with a HIGHER priority than the one in its way asks that
   model's running requests to stop (the proxy cancels them with a 503), then swaps in. Equal
   or higher priorities are never stopped.
"""

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Iterable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any

from llm_manager.core.errors import (
    InvalidInputError,
    NotFoundError,
    UnavailableError,
    UnknownModelError,
)
from llm_manager.core.models_config import EngineConfig, ModelSpec
from llm_manager.engine.backend import (
    BackendBusyError,
    BackendError,
    BackendSilentError,
    VllmBackend,
)
from llm_manager.engine.states import HOLDS_GPU, Diagnosis, GpuTime, ModelRuntime, State
from llm_manager.schemas.status import (
    EventOut,
    GpuHolder,
    ModelStatus,
    ServerGpu,
    ServerStatus,
    StatusOut,
)

log = logging.getLogger(__name__)

_RECHECK_INTERVAL_S = 1.0  # waiters re-evaluate at least this often (timers expire silently)
_ABORT_SETTLE_S = 3.0  # least time between a cancelled request and /sleep (see _drain)
_CALIBRATE_GAP_S = 0.5  # before a stop: gap between the two counter readings
_QUIET_S = 2.0  # the engine counts as stopped once it has processed no tokens for this long
_QUIET_LIMIT_S = 20.0  # ... and a model still working after this long is left alone
_UNPROVEN_S = 900.0  # how long a model that may still run an earlier router's requests stays awake
_FOUND_AWAKE = frozenset({"startup", "adopted"})  # sleeps of models we found awake, not served
_ASLEEP_CHECK_S = 1.0  # a sleeping container is asked whether it is still there at most this often
_AWAKE_CHECK_S = 5.0  # ... an awake one this often (a failed request asks at once)
_CACHE_READ_S = 60.0  # vLLM's prefix cache counters of an awake model are read this often
_DOWN_RETRIES = 2  # a failed check is repeated this many times before the model counts as down
_DOWN_RETRY_GAP_S = 1.0  # ... this far apart (a loaded server can miss one answer)
_STALL_LIMIT_S = 600.0  # silent, with requests, and nothing got done for this long: hung
_REPROBE_GAP_S = 1.0  # a request for a DOWN model asks whether it is back, at most this often
_MIN_REPORTED_WAIT_S = 0.05  # shorter waits are not counted as "had to wait"
_EXPLAIN_LIMIT_S = 8.0  # asking the server's agent why a container is silent may take this long
_AUTO_RESTART_GAP_S = 60.0  # least time between two automatic restarts of one container
_AUTO_RESTART_RESET_S = 600.0  # a model up this long after a restart starts counting from zero
_LOADING_LIMIT_S = 30 * 60.0  # a (re)started container counts as loading at most this long
_EVENT_HISTORY = 200
_RETRY_AFTER_QUEUE_S = 10
_RETRY_AFTER_DOWN_S = 10
_RETRY_AFTER_FAILED_SWAP_S = 15


def _down_message(model: ModelRuntime) -> str:
    if model.starting:
        return f"model {model.name} is still starting: {model.detail or 'the container is loading'}"
    return f"model {model.name} backend is down" + (f": {model.detail}" if model.detail else "")


def _down_detail(model: ModelRuntime) -> str:
    return model.detail or "container stopped or unreachable"


def _is_down(model: ModelRuntime) -> bool:
    return model.state is State.DOWN  # a function, so the type checker re-reads it after awaits


def _is_loading(model: ModelRuntime, now: float) -> bool:
    """Is the model's container loading, so that it needs its GPUs' memory although not awake?"""
    if model.state in (State.AWAKE, State.WAKING, State.SLEEPING):
        return False  # it holds its GPUs anyway
    return model.loading_until > now or (model.state is State.DOWN and model.starting)


class _Verdict(Enum):
    GO = auto()  # model is ready: take a slot
    WAIT = auto()  # not yet: wait and re-check


@dataclass(frozen=True)
class _Swap:
    """Wake ``target`` after putting ``to_sleep`` (models in its way) to sleep."""

    target: ModelRuntime
    to_sleep: list[ModelRuntime]


class Manager:
    """Owns the state of every model and performs wake/sleep transitions."""

    def __init__(
        self,
        config: EngineConfig,
        backend: VllmBackend,
        models: dict[str, ModelSpec] | None = None,
        *,
        starting: bool = False,
    ) -> None:
        self.config = config
        self._backend = backend
        self.models = {name: ModelRuntime(name, spec) for name, spec in (models or {}).items()}
        self._cond = asyncio.Condition()
        # True until ``startup`` has found out where every container is. Requests wait for it.
        self._starting = starting
        self._tasks: set[asyncio.Task[Any]] = set()
        self.started_at = time.time()
        self.events: deque[EventOut] = deque(maxlen=_EVENT_HISTORY)  # newest last
        self.event_sink: Callable[[EventOut], None] | None = None  # persists events
        self.gpu_time_sink: Callable[[str, GpuTime], None] | None = None  # persists GPU time
        # Restarts a model's container; True when the request went out, False when its agent is not
        # connected (nothing was tried, so no attempt is used up). Raises when the container is
        # gone.
        self.restart_container: Callable[[ModelSpec], Awaitable[bool]] | None = None
        # Asks the server's agent why a container does not answer (set by the application).
        self.diagnose: Callable[[ModelSpec], Awaitable[Diagnosis | None]] | None = None

    # ------------------------------------------------------------------ helpers
    def resolve(self, name: str) -> ModelRuntime:
        """Find a model by its configured name or by vLLM's own served name."""
        if name in self.models:
            return self.models[name]
        for model in self.models.values():
            if model.served_name == name:
                return model
        raise UnknownModelError(name)

    def collect_gpu_time(self) -> None:
        """Hand the GPU time each model used since the last call to ``gpu_time_sink``."""
        for model in self.models.values():
            self._report_gpu_time(model)

    def discard_gpu_time(self) -> None:
        """Start counting afresh: what came before is not this process's to report."""
        for model in self.models.values():
            model.take_gpu_time()

    def _report_gpu_time(self, model: ModelRuntime) -> None:
        used = model.take_gpu_time()
        if used.awake <= 0 or self.gpu_time_sink is None:
            return
        try:
            self.gpu_time_sink(model.name, used)
        except Exception:
            log.exception("GPU time sink failed")

    def note(self, kind: str, detail: str, model: str | None = None) -> None:
        """Put an event in the history (used by the alert watcher)."""
        self._event(self.models.get(model) if model else None, kind, detail)

    def _event(self, model: ModelRuntime | None, kind: str, detail: str = "") -> None:
        event = EventOut(
            t=time.time(), model=model.name if model else None, kind=kind, detail=detail
        )
        self.events.append(event)
        if self.event_sink is not None:
            try:
                self.event_sink(event)
            except Exception:
                log.exception("event sink failed")

    def _spawn[T](self, coro: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Run a coroutine as a tracked task (kept referenced until it finishes)."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)

        def _done(finished: asyncio.Task[Any]) -> None:
            self._tasks.discard(finished)
            if not finished.cancelled():
                finished.exception()  # mark retrieved, avoids "never retrieved" warnings

        task.add_done_callback(_done)
        return task

    async def _set_state(
        self, model: ModelRuntime, state: State, *, take_slot: bool = False
    ) -> None:
        async with self._cond:
            model.state = state
            if state is State.AWAKE:
                model.awake_since = model.last_used = time.monotonic()
            if state in (State.AWAKE, State.ASLEEP):
                model.preempt_event.clear()  # a stop request never outlives the swap it served
                model.stop_requested = False
            if take_slot:  # hand the waker its slot before anyone can put the model to sleep
                model.inflight += 1
            self._cond.notify_all()

    async def _notify(self) -> None:
        async with self._cond:
            self._cond.notify_all()

    # -------------------------------------------------------------- transitions
    async def _probe(self, model: ModelRuntime, *, explain: bool = True) -> State:
        """Ask the container what state it is really in (and, if it is silent, why)."""
        try:
            asleep = await self._backend.is_sleeping(model.spec)
        except BackendError as exc:
            model.silent = isinstance(exc, BackendSilentError)
            model.unchecked = isinstance(exc, BackendBusyError)
            if not model.silent and not model.unchecked:
                model.progress_at = None  # refused or broken, which being busy does not explain
            log.warning("model %s unreachable: %s", model.name, exc)
            if explain and not model.unchecked:
                await self._explain(model)
            return State.DOWN
        if model.state is State.DOWN:
            model.loading_until = float("-inf")  # it answers: loaded
        model.unchecked = False
        model.starting = False
        model.detail = None
        model.reached = True
        model.progress_at = None
        model.hung_event.clear()
        return State.ASLEEP if asleep else State.AWAKE

    async def _explain(self, model: ModelRuntime) -> None:
        """Ask the server's agent whether the silent container is loading or has failed."""
        diagnosis: Diagnosis | None = None
        if self.diagnose is not None and model.spec.container is not None:
            try:
                diagnosis = await asyncio.wait_for(self.diagnose(model.spec), _EXPLAIN_LIMIT_S)
            except Exception as exc:  # noqa: BLE001 - a courtesy: never let it break a probe
                log.debug("could not explain why %s is silent: %r", model.name, exc)
        model.starting = diagnosis.starting if diagnosis else False
        model.detail = diagnosis.detail if diagnosis else None
        if diagnosis is not None and not diagnosis.starting:
            model.loading_until = float("-inf")  # it failed: it no longer needs the GPU

    async def _go_to_sleep(
        self, model: ModelRuntime, reason: str, *, inherited: bool = False
    ) -> bool:
        """Sleep a model already marked SLEEPING. Returns True if it is now asleep.

        ``inherited``: the first time this router sees the container, and it is awake: requests
        of an earlier router process (a deploy) may still be running in it.
        """
        if inherited and not await self._can_prove_idle(model):
            await self._keep_awake(model)
            return False
        if reason in _FOUND_AWAKE:
            # We did not start this model's work, so requests of an earlier router process may
            # still be running in it (the connection is gone, vLLM has not noticed). Treat them
            # like cancelled ones: prove the engine idle before its memory is freed.
            model.aborted_at = max(model.aborted_at, time.monotonic())
        try:
            drained = await self._drain(model)
            await self._backend.sleep(model.spec)
        except BackendError as exc:
            log.exception("sleeping %s failed", model.name)
            self._event(model, "sleep_failed", str(exc))
            new_state = await self._probe(model)
        else:
            new_state = State.ASLEEP
            model.sleeps += 1
            model.aborted_at = float("-inf")
            self._event(model, "sleep", f"{reason} ({drained})" if drained else reason)
            log.info("model %s -> asleep (%s)", model.name, reason)
        await self._set_state(model, new_state)
        return new_state is State.ASLEEP

    async def _can_prove_idle(self, model: ModelRuntime) -> bool:
        """Can anything make sure no request is left behind before this model is slept?"""
        if await self._backend.sleep_aborts_requests(model.spec):
            return True
        return await self._backend.activity(model.spec) is not None  # counters to watch

    async def _keep_awake(self, model: ModelRuntime) -> None:
        """Leave a model awake that may be working for a router that is gone.

        vLLM neither aborts on /sleep nor says whether it is busy, so sleeping it now could free
        the GPU under a running request and kill the engine. It keeps serving; after
        ``_UNPROVEN_S`` any such request has had its time and the model can be slept as usual.
        """
        model.unproven_until = time.monotonic() + _UNPROVEN_S
        detail = (
            f"found awake and not put to sleep for {_UNPROVEN_S / 60:.0f} min: it may still be "
            "running requests from before, and this vLLM neither aborts them on sleep nor "
            "reports activity (/metrics). Models that need its GPU wait; restarting its "
            "container frees it at once"
        )
        self._event(model, "kept_awake", detail)
        log.warning("model %s: %s", model.name, detail)
        await self._set_state(model, State.AWAKE)

    def fresh(self, name: str) -> None:
        """The container was just (re)started: nothing from before can be running in it."""
        model = self._get(name)
        model.reached = True
        model.unproven_until = float("-inf")

    async def _drain(self, model: ModelRuntime) -> str:
        """Make sure vLLM has really dropped cancelled requests before its GPU memory is freed.

        A /sleep that lands while the engine still has such a request frees the weights under
        it, and the next step kills the engine ("illegal memory access"). vLLM says nothing
        reliable about that (its "running" gauge keeps the last value or stays 0), but its token
        counters only move while it works. So: wait until they have been still for a while.
        Raises BackendError, and the model is not slept, if it is still working after the limit.
        Returns a short description for the history ("" if nothing had been cancelled).
        """
        if model.aborted_at == float("-inf"):
            return ""
        if await self._backend.sleep_aborts_requests(model.spec):
            return "vLLM aborts leftover requests itself"
        if model.counters_work or (
            model.counters_work is None and await self._backend.activity(model.spec) is not None
        ):
            waited = await self._backend.wait_until_quiet(
                model.spec, quiet_s=_QUIET_S, limit_s=_QUIET_LIMIT_S
            )
            how = f"engine quiet after {waited:.1f}s"
        else:  # no usable counters: only a fixed pause is left
            how = "fixed pause, engine activity unknown"
        if (settle := model.aborted_at + _ABORT_SETTLE_S - time.monotonic()) > 0:
            await asyncio.sleep(settle)
        return how

    async def _wake_and_verify(self, model: ModelRuntime) -> None:
        """Call ``/wake_up`` and confirm the container no longer reports sleeping."""
        await self._backend.wake(model.spec)
        if await self._backend.is_sleeping(model.spec):
            raise BackendError("still reports sleeping after wake_up")

    async def _wake(self, model: ModelRuntime, *, take_slot: bool) -> bool:
        """Wake a model already marked WAKING. Returns True if it is now awake."""
        started = time.monotonic()
        try:
            await self._wake_and_verify(model)
        except BackendError as exc:
            log.exception("waking %s failed", model.name)
            self._event(model, "wake_failed", str(exc))
            new_state = await self._probe(model)
        else:
            new_state = State.AWAKE
        await self._set_state(model, new_state, take_slot=take_slot and new_state is State.AWAKE)
        if new_state is State.AWAKE:
            elapsed = time.monotonic() - started
            model.wakes += 1
            model.wake_total_s += elapsed
            model.last_wake_s = elapsed
            self._event(model, "woke", f"{elapsed:.2f}s")
            log.info("model %s -> awake in %.2fs", model.name, elapsed)
        return new_state is State.AWAKE

    async def _run_swap(self, swap: _Swap) -> ModelRuntime:
        target = swap.target
        try:
            slept = await asyncio.gather(
                *(self._go_to_sleep(o, f"swap for {target.name}") for o in swap.to_sleep)
            )
            if not all(slept):
                await self._set_state(target, State.ASLEEP)
                raise UnavailableError(
                    f"could not free the GPU for {target.name}", _RETRY_AFTER_FAILED_SWAP_S
                )
        finally:
            target.awaiting_gpu = False  # from here on its GPU time counts again
        if not await self._wake(target, take_slot=True):
            raise UnavailableError(
                f"model {target.name} failed to wake", _RETRY_AFTER_FAILED_SWAP_S
            )
        return target

    # ---------------------------------------------------------------- decisions
    def _decide(self, model: ModelRuntime, waited_s: float = 0.0) -> _Verdict | _Swap:
        """Decide what a request for ``model`` must do. Called with the lock held."""
        now = time.monotonic()
        if self._starting:
            return _Verdict.WAIT  # states are not known yet; DOWN would be a guess
        if model.state is State.DOWN:
            raise UnavailableError(_down_message(model), _RETRY_AFTER_DOWN_S)
        if model.state is State.AWAKE:
            if model.unproven_until > now:
                return _Verdict.GO  # nobody can swap it out yet, so there is no turn to give up
            for other in self._competitors(model):
                if other.spec.priority > model.spec.priority:
                    return _Verdict.WAIT  # a more important model is waiting: yield at once
                if (
                    other.spec.priority == model.spec.priority
                    and now - model.awake_since >= self.config.min_awake_s
                ):
                    return _Verdict.WAIT  # we had our turn: let the waiting model swap in
            return _Verdict.GO
        if model.state in (State.WAKING, State.SLEEPING):
            return _Verdict.WAIT
        # ASLEEP: who is in the way?
        in_the_way = [
            other
            for other in self.models.values()
            if other is not model
            and other.spec.gpu_slots & model.spec.gpu_slots
            and other.state not in (State.ASLEEP, State.DOWN)
        ]
        if any(o.state in (State.WAKING, State.SLEEPING) for o in in_the_way):
            return _Verdict.WAIT
        if any(
            _is_loading(o, now)
            for o in self.models.values()
            if o is not model and o.spec.gpu_slots & model.spec.gpu_slots
        ):
            return _Verdict.WAIT  # a container is loading on its GPU and needs all the memory
        if any(o.spec.priority > model.spec.priority for o in self._competitors(model)):
            return _Verdict.WAIT  # a more important model is also waiting: it goes first
        busy = [o for o in in_the_way if o.inflight]
        if busy:  # drain: never sleep a model that is serving requests ...
            self._preempt_if_due(model, busy, waited_s)  # ... unless it must give way
            return _Verdict.WAIT
        if any(o.unproven_until > now for o in in_the_way):
            return _Verdict.WAIT  # it may be working for a router that is gone (see _keep_awake)
        if any(
            o.spec.priority > model.spec.priority
            and now - o.last_used < self.config.priority_hold_s
            for o in in_the_way
        ):
            return _Verdict.WAIT  # never interrupt a more important model that just served
        return _Swap(model, in_the_way)

    def _preempt_if_due(
        self, model: ModelRuntime, busy: list[ModelRuntime], waited_s: float
    ) -> None:
        """Ask ``busy`` models to stop their running requests once ``model`` waited long enough.

        Only when every one of them has a strictly lower priority; the proxy does the stopping,
        and the swap happens as soon as the slots are given back. Called with the lock held.
        """
        limit = self.config.preempt_after_s
        if limit is None or waited_s < limit:
            return
        if any(o.spec.priority >= model.spec.priority for o in busy):
            return
        for victim in busy:
            if not victim.stop_requested:
                victim.stop_requested = True
                self._spawn(self._stop_requests(victim, model.name, waited_s))

    async def _stop_requests(self, victim: ModelRuntime, target: str, waited_s: float) -> None:
        """Cancel the victim's running requests, but only if its engine can be proven idle after.

        The victim is certainly busy now, so this is the moment to check that its token counters
        move; later they are what proves the engine stopped (see ``_drain``). Without that proof
        the requests are left alone: freeing the GPU under a request vLLM has not dropped kills
        its engine, and nothing else says when it has.
        """
        if await self._backend.sleep_aborts_requests(victim.spec):
            problem = ""  # new vLLM: /sleep itself aborts what is still running, no proof needed
        else:
            problem = await self._backend.check_counters(victim.spec, _CALIBRATE_GAP_S)
            victim.counters_work = not problem
        if not victim.stop_requested or victim.state is not State.AWAKE or not victim.inflight:
            return  # the requests ended (or the swap went ahead) while we were looking
        if problem:
            detail = (
                f"NOT stopped for {target} after {waited_s:.0f}s, because the engine could not be "
                f"proven idle afterwards: {problem}"
            )
            self._event(victim, "preempt", detail)
            log.warning("model %s: %s", victim.name, detail)
            return  # stop_requested stays set, so this is not tried again until the model sleeps
        victim.preempt_event.set()
        detail = f"{victim.inflight} running request(s) stopped for {target}"
        if self.config.resume_hold_s > 0:
            detail += " (those that had not started answering are held and run again afterwards)"
        how = "token counters move" if victim.counters_work else "vLLM aborts on sleep"
        self._event(victim, "preempt", f"{detail} (waited {waited_s:.0f}s, {how})")
        log.warning("model %s: %s after %.0fs", victim.name, detail, waited_s)

    def _competitors(self, model: ModelRuntime) -> list[ModelRuntime]:
        """Sleeping models that share a GPU with ``model`` and have requests waiting."""
        return [
            other
            for other in self.models.values()
            if other is not model
            and other.waiting
            and other.state is State.ASLEEP
            and other.spec.gpu_slots & model.spec.gpu_slots
        ]

    # --------------------------------------------------------------- public API
    async def acquire(self, name: str, timeout_s: float | None = None) -> ModelRuntime:
        """Wait until the model is awake and reserve a slot on it. Pair with ``release``.

        ``timeout_s`` replaces the queue timeout: a request that was stopped for a more important
        model keeps waiting for as long as it may be held, which can be longer.
        """
        model = self.resolve(name)
        started = time.monotonic()
        try:
            result = await self._acquire(model, timeout_s)
        except UnavailableError as exc:
            model.rejected += 1
            self._event(model, "rejected", str(exc))
            raise
        waited = time.monotonic() - started
        if waited > _MIN_REPORTED_WAIT_S:
            model.waits += 1
            model.wait_total_s += waited
            model.wait_max_s = max(model.wait_max_s, waited)
        return result

    async def _acquire(self, model: ModelRuntime, timeout_s: float | None = None) -> ModelRuntime:
        waiting_since = time.monotonic()
        model.waiting += 1
        try:
            while True:
                swap: _Swap | None = None
                if model.state is State.DOWN:  # maybe it is back: do not wait for the next sweep
                    await self._readopt(model, min_gap_s=_REPROBE_GAP_S)
                async with self._cond:
                    verdict = self._decide(model, time.monotonic() - waiting_since)
                    if verdict is _Verdict.GO:
                        model.inflight += 1
                        model.last_used = time.monotonic()
                        model.preempt_event.clear()  # nobody more important is waiting any more
                        model.stop_requested = False
                        return model
                    if isinstance(verdict, _Swap):
                        swap = verdict
                        swap.target.awaiting_gpu = bool(swap.to_sleep)
                        swap.target.state = State.WAKING
                        for other in swap.to_sleep:
                            other.state = State.SLEEPING
                    else:
                        # Read live, so a changed queue timeout also applies to waiting requests.
                        limit = self.config.queue_timeout_s if timeout_s is None else timeout_s
                        remaining = waiting_since + limit - time.monotonic()
                        if remaining <= 0:
                            what = (
                                "timed out waiting for"
                                if timeout_s is None
                                else "was stopped for a more important model and could not run "
                                "again in time:"
                            )
                            raise UnavailableError(f"{what} {model.name}", _RETRY_AFTER_QUEUE_S)
                        # Re-evaluate at least every second: min_awake timers expire silently.
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(
                                self._cond.wait(), min(remaining, _RECHECK_INTERVAL_S)
                            )
                        continue
                # Run the swap outside the lock, shielded so a client disconnect cannot
                # leave a model stuck in WAKING/SLEEPING.
                task = self._spawn(self._run_swap(swap))
                try:
                    return await asyncio.shield(task)
                except asyncio.CancelledError:
                    # The swap still finishes and hands us a slot nobody wants: give it back.
                    task.add_done_callback(lambda t: self._release_if_ok(model, t))
                    raise
        finally:
            model.waiting -= 1

    def _release_if_ok(self, model: ModelRuntime, task: asyncio.Task[ModelRuntime]) -> None:
        if not task.cancelled() and task.exception() is None:
            self.release(model)

    def release(self, model: ModelRuntime, *, aborted: bool = False) -> None:
        """Give back a slot. Synchronous on purpose: must work while a request is cancelled.

        ``aborted`` means the request did not finish: the client left or it was stopped. vLLM
        only drops such a request a moment later, so the model must not be slept right away.
        """
        model.inflight = max(0, model.inflight - 1)
        model.last_used = time.monotonic()
        if aborted:
            model.aborted_at = model.last_used
        else:
            model.finished_at = model.last_used
        self._spawn(self._notify())

    def hold_begin(self, model: ModelRuntime) -> None:
        """A request of ``model`` was stopped before its answer began and now waits to run again."""
        model.held_now += 1

    def hold_end(self, model: ModelRuntime, held_s: float, resumed: bool) -> None:
        """A held request is over: it ran again (``resumed``), timed out, or the client left."""
        model.held_now = max(0, model.held_now - 1)
        if resumed:
            model.resumed += 1
            self._event(
                model, "resumed", f"a stopped request ran again after waiting {held_s:.0f}s"
            )

    @staticmethod
    def record_result(model: ModelRuntime, status: int | None) -> None:
        """Count a proxied request; ``status`` is None if the backend was unreachable."""
        model.requests += 1
        if status is None or status >= 400:
            model.errors += 1

    def suspect(self, model: ModelRuntime) -> None:
        """A request to ``model`` failed as if its container had died: ask it now, not later.

        An awake model under steady traffic never goes idle, so without this a crashed engine
        would show as awake (and count GPU time) until a person noticed.
        """
        if model.state is not State.AWAKE or model.reprobing:
            return
        if time.monotonic() - model.checked_at < _REPROBE_GAP_S:
            return
        model.reprobing = True
        model.checked_at = time.monotonic()
        self._spawn(self._recheck_awake(model))

    # ----------------------------------------------------------------- registry
    def _check_names(self, name: str, spec: ModelSpec, *, ignore: str | None = None) -> None:
        """Names must stay unambiguous: a request's model name must match exactly one model."""
        for other_name, other in self.models.items():
            if other_name == ignore:
                continue
            taken = {other_name, other.served_name}
            if name in taken or spec.served_name in taken:
                raise InvalidInputError(f"the name '{name}' or its served name is already in use")

    def _get(self, name: str) -> ModelRuntime:
        try:
            return self.models[name]
        except KeyError:
            raise NotFoundError(f"model '{name}' is not registered") from None

    @staticmethod
    def _require_idle(model: ModelRuntime, action: str) -> None:
        if model.state not in (State.ASLEEP, State.DOWN) or model.inflight or model.waiting:
            raise InvalidInputError(
                f"{model.name} is {model.state.value} with {model.inflight} running and "
                f"{model.waiting} waiting request(s): put it to sleep first to {action}"
            )

    async def register(self, name: str, spec: ModelSpec) -> ModelRuntime:
        """Start managing a container that is already running. It is put to sleep if awake."""
        async with self._cond:
            self._check_names(name, spec)
            model = ModelRuntime(name, spec)  # DOWN until probed: requests get a clean 503
            self.models[name] = model
        state = await self._probe(model)
        if state is State.AWAKE:
            async with self._cond:
                model.state = State.SLEEPING
            await self._go_to_sleep(model, "registered")
        else:
            await self._set_state(model, state)
        shown = model.shown_state
        self._event(model, "registered", f"{shown} on {spec.server} GPU {sorted(spec.gpus)}")
        return model

    async def update(self, name: str, spec: ModelSpec) -> ModelRuntime:
        """Change a model's settings. Where it runs can only change while it is idle."""
        async with self._cond:
            model = self._get(name)
            self._check_names(name, spec, ignore=name)
            old = model.spec
            moved = (old.url, old.served_name, old.server, old.gpus) != (
                spec.url,
                spec.served_name,
                spec.server,
                spec.gpus,
            )
            if moved:
                self._require_idle(model, "change its address, name, server or GPUs")
            model.spec = spec
            if moved:
                model.state = State.DOWN
            self._cond.notify_all()
        if moved:
            await self._set_state(model, await self._probe(model))
        self._event(model, "updated", f"priority {spec.priority}, idle {spec.idle_minutes:g} min")
        return model

    async def remove(self, name: str) -> None:
        """Stop managing a model (its container is left alone). It must be idle."""
        async with self._cond:
            model = self._get(name)
            self._require_idle(model, "remove it")
            self._report_gpu_time(model)  # what it used until now stays on record
            del self.models[name]
            self._cond.notify_all()
        self._event(model, "removed")

    async def sleep_now(self, name: str) -> None:
        """Put an awake model to sleep right away (only if no request is running on it)."""
        async with self._cond:
            model = self._get(name)
            if model.state is State.ASLEEP:
                return
            if model.state is not State.AWAKE or model.inflight or model.waiting:
                raise InvalidInputError(
                    f"{name} is {model.state.value} with {model.inflight} running and "
                    f"{model.waiting} waiting request(s); try again when it is idle"
                )
            if model.unproven_until > time.monotonic():
                raise InvalidInputError(
                    f"{name} may still be running requests from before the router restarted, "
                    "and vLLM cannot say: restart its container, or try again later"
                )
            model.state = State.SLEEPING
        await self._go_to_sleep(model, "manual")

    def begin_loading(self, name: str) -> None:
        """Wakeful just (re)started this model's container: it needs its GPUs while it loads."""
        self._get(name).loading_until = time.monotonic() + _LOADING_LIMIT_S

    def end_loading(self, name: str) -> None:
        """The start did not happen after all."""
        if name in self.models:
            self.models[name].loading_until = float("-inf")

    async def make_room(
        self, server: str, gpus: Iterable[int], *, action: str, keep: str | None = None
    ) -> None:
        """Put the models awake on these GPUs to sleep before a container starts loading there.

        vLLM measures the free GPU memory while it loads, so a neighbour that is awake makes it
        run out of memory. Refused while a neighbour is busy (``action`` says what for).
        ``keep``: the model whose own container is being started; it is not a neighbour.
        """
        slots = {(server, gpu) for gpu in gpus}
        now = time.monotonic()
        async with self._cond:
            awake = [
                m
                for m in self.models.values()
                if m.name != keep
                and m.spec.gpu_slots & slots
                and m.state not in (State.ASLEEP, State.DOWN)
            ]
            busy = [
                m
                for m in awake
                if m.state is not State.AWAKE or m.inflight or m.waiting or m.unproven_until > now
            ]
            if busy:
                names = ", ".join(sorted(m.name for m in busy))
                raise InvalidInputError(
                    f"{names} is in use on the same GPU: wait until it is idle to {action}"
                )
            for m in awake:
                m.state = State.SLEEPING
        reason = f"room for {keep}" if keep else "room for a new container"
        slept = await asyncio.gather(*(self._go_to_sleep(m, reason) for m in awake))
        if not all(slept):
            raise UnavailableError(
                f"could not free the GPU to {action}", _RETRY_AFTER_FAILED_SWAP_S
            )

    def require_quiet(self, name: str, action: str) -> None:
        """Refuse ``action`` on a model's container while the model is busy or changing state."""
        model = self._get(name)
        if (
            model.state in (State.WAKING, State.SLEEPING)
            or model.inflight
            or model.waiting
            or model.stop_requested
        ):
            raise InvalidInputError(
                f"{name} is {model.state.value} with {model.inflight} running and "
                f"{model.waiting} waiting request(s): wait until it is idle to {action}"
            )

    async def refresh(self, name: str) -> None:
        """Look at a model's container right now, after it was started, stopped or restarted.

        Without this the scheduler would find out on its own within a few seconds; this just
        makes the dashboard and the next request see the truth at once.
        """
        model = self._get(name)
        first_sight = not model.reached
        found = await self._probe(model)
        if found is not State.DOWN:
            model.loading_until = float("-inf")  # it answers: loaded (or never went away)
        sleep_it = False
        async with self._cond:
            if model.state in (State.WAKING, State.SLEEPING) or model.inflight or model.waiting:
                return  # in motion: its own transition will settle it
            if found is State.DOWN and model.state is not State.DOWN:
                model.state = State.DOWN
                self._event(model, "went_down", _down_detail(model))
            elif found is not State.DOWN and model.state is State.DOWN:
                model.state = State.SLEEPING if found is State.AWAKE else State.ASLEEP
                sleep_it = found is State.AWAKE
                self._event(model, "back_online", found.value)
            elif found is State.AWAKE and model.state is State.ASLEEP:
                model.state = State.SLEEPING  # restarted fresh, so awake again
                sleep_it = True
                self._event(model, "back_online", "awake")
            self._cond.notify_all()
        if sleep_it:
            await self._go_to_sleep(model, "adopted", inherited=first_sight)

    async def reconfigure(self, config: EngineConfig) -> None:
        """Apply new timings at once; requests that are already waiting use them too."""
        async with self._cond:
            self.config = config
            self._backend.configure(
                sleep_level=config.sleep_level,
                sleep_timeout_s=config.sleep_timeout_s,
                wake_timeout_s=config.wake_timeout_s,
            )
            self._cond.notify_all()

    # ---------------------------------------------------------- background jobs
    async def startup(self) -> None:
        """Find out where every container really is, then put all awake ones to sleep.

        Meant to run in the background while the server already answers: requests for a
        model wait (up to the queue timeout) until this has finished.
        """
        self._starting = True
        try:
            for model in list(self.models.values()):
                model.state = await self._probe(model, explain=False)  # agents may not be here yet
            for model in list(self.models.values()):
                if model.state is State.AWAKE:
                    async with self._cond:
                        model.state = State.SLEEPING
                    await self._go_to_sleep(model, "startup", inherited=True)
            summary = ", ".join(f"{n}={m.state.value}" for n, m in self.models.items())
            self._event(None, "startup", summary)
            for model in self.models.values():
                model.checked_at = time.monotonic()  # just probed: the next check is due later
        finally:
            async with self._cond:
                self._starting = False
                self._cond.notify_all()

    async def wait_until_started(self) -> None:
        """Return once ``startup`` has finished (at once if it never began)."""
        async with self._cond:
            await self._cond.wait_for(lambda: not self._starting)

    async def reap_once(self) -> None:
        """Sleep idle models, re-adopt containers that came back, notice ones that went away."""
        now = time.monotonic()
        idle: list[ModelRuntime] = []
        down: list[ModelRuntime] = []
        asleep: list[ModelRuntime] = []
        awake: list[ModelRuntime] = []
        async with self._cond:
            for model in self.models.values():
                if (
                    model.state is State.AWAKE
                    and model.inflight == 0
                    and model.unproven_until <= now
                    and now - model.last_used > model.spec.idle_seconds
                ):
                    model.state = State.SLEEPING
                    idle.append(model)
                elif model.state is State.DOWN:
                    down.append(model)
                elif model.state is State.ASLEEP and now - model.checked_at >= _ASLEEP_CHECK_S:
                    model.checked_at = now
                    asleep.append(model)
                elif (
                    model.state is State.AWAKE
                    and not model.reprobing
                    and now - model.checked_at >= _AWAKE_CHECK_S
                ):
                    model.checked_at = now
                    model.reprobing = True
                    awake.append(model)
        for model in awake:  # in the background: a dead engine can take a while to not answer
            self._spawn(self._recheck_awake(model))
        for model in self.models.values():
            if self._cache_due(model, now):
                model.cache_reading = True
                self._spawn(self._read_cache(model))
        await asyncio.gather(*(self._go_to_sleep(m, "idle") for m in idle))
        for model in down:
            await self._readopt(model, min_gap_s=0.0)
            self._maybe_auto_restart(model)
        for model in self.models.values():
            steady = now - model.last_restart > _AUTO_RESTART_RESET_S
            if model.restarts and model.state is not State.DOWN and steady:
                model.restarts, model.gave_up = (
                    0,
                    False,
                )  # it ran steadily: a new crash starts afresh
        await asyncio.gather(*(self._recheck_asleep(m) for m in asleep))

    @staticmethod
    def _cache_due(model: ModelRuntime, now: float) -> bool:
        """Read the prefix cache counters now? Awake: once a minute; asleep: once, to catch up."""
        if model.state is State.AWAKE:
            model.cache_moved = True  # even if it falls asleep before its next minute is up
        if model.cache_reading or now - model.cache_read_at < _CACHE_READ_S:
            return False
        return model.state is State.AWAKE or (model.state is State.ASLEEP and model.cache_moved)

    async def _read_cache(self, model: ModelRuntime) -> None:
        """Keep the latest prefix cache counters of ``model`` (they count from its start)."""
        try:
            awake = model.state is State.AWAKE
            counters = await self._backend.cache_counters(model.spec)
            model.cache_read_at = time.monotonic()
            if counters is not None:
                model.cache_queried, model.cache_hits = counters
                model.cache_moved = awake  # read once more after it falls asleep
        finally:
            model.cache_reading = False

    def hold(self, name: str, held: bool) -> None:
        """A person stopped (or started) the container: stay out of its way while it is stopped."""
        model = self._get(name)
        model.held = held
        if not held:
            model.restarts, model.gave_up = 0, False

    def _maybe_auto_restart(self, model: ModelRuntime) -> None:
        """Restart a crashed container up to ``auto_restart_max`` times in a row."""
        limit = self.config.auto_restart_max
        if (
            limit <= 0
            or self.restart_container is None
            or self._starting
            or model.state is not State.DOWN
            or model.starting  # still loading: not a crash
            or model.held
            or model.spec.container is None
            or model.restarting
        ):
            return
        if model.restarts >= limit:
            if not model.gave_up:
                model.gave_up = True
                self._event(
                    model,
                    "restart_gave_up",
                    f"still down after {limit} automatic restart(s): {_down_detail(model)}",
                )
            return
        if time.monotonic() - model.last_restart < _AUTO_RESTART_GAP_S:
            return
        model.restarting = True
        self._spawn(self._auto_restart(model, limit))

    async def _auto_restart(self, model: ModelRuntime, limit: int) -> None:
        reason = _down_detail(model)
        model.last_restart = (
            time.monotonic()
        )  # a failed or refused try is not repeated for a minute
        try:
            restart = self.restart_container
            if restart is None:
                return
            try:  # an awake neighbour would make the restarted container run out of GPU memory
                await self.make_room(
                    model.spec.server, model.spec.gpus, action="restart", keep=model.name
                )
            except (InvalidInputError, UnavailableError) as busy:
                log.info("restart of %s waits: %s", model.name, busy)
                return  # tried again after _AUTO_RESTART_GAP_S, no attempt used up
            model.loading_until = time.monotonic() + _LOADING_LIMIT_S
            if not await restart(model.spec):
                model.loading_until = float("-inf")
                return  # its agent is not connected: nothing was tried
            self.fresh(model.name)
            model.restarts += 1
            model.last_restart = time.monotonic()
            self._event(model, "auto_restart", f"attempt {model.restarts} of {limit}: {reason}")
            log.warning(
                "restarted the container of model %s automatically (%d of %d): %s",
                model.name,
                model.restarts,
                limit,
                reason,
            )
        except Exception as error:  # noqa: BLE001 - any failure ends the automatic attempts
            model.restarts = limit  # a container that cannot be restarted will not get better
            model.last_restart = time.monotonic()
            self._event(model, "restart_failed", f"could not restart the container: {error}")
        finally:
            model.restarting = False

    async def _readopt(self, model: ModelRuntime, *, min_gap_s: float) -> None:
        """Ask a DOWN model whether it is back; adopt it (asleep, or put to sleep) if it is."""
        now = time.monotonic()
        if model.state is not State.DOWN or model.reprobing or now - model.checked_at < min_gap_s:
            return
        model.reprobing = True
        model.checked_at = now
        first_sight = not model.reached
        try:
            found = await self._probe(model)
            if found is State.DOWN:
                return
            async with self._cond:
                if not _is_down(model):
                    return  # someone else got there first
                model.state = State.ASLEEP if found is State.ASLEEP else State.SLEEPING
                self._cond.notify_all()
        finally:
            model.reprobing = False
        self._event(model, "back_online", found.value)
        if found is State.AWAKE:
            if model.inflight:  # it was serving when it was marked down: never sleep it under them
                await self._set_state(model, State.AWAKE)
                return
            await self._go_to_sleep(model, "adopted", inherited=first_sight)

    async def _recheck_awake(self, model: ModelRuntime) -> None:
        """An awake model may have crashed (its container stopped, or its engine no longer answers).

        Called with ``model.reprobing`` set. A model that does not answer three checks in a row is
        marked down: requests get a clean 503 at once, its GPU time stops, an alert and automatic
        restarts follow as for any other down model. Unless it is only busy (see ``_is_busy``).
        One that hangs with requests on it also has those requests ended.
        """
        asked = time.monotonic()
        try:
            found = await self._probe(model, explain=False)
            for _ in range(_DOWN_RETRIES):  # one missed answer is not a crash
                if found is not State.DOWN:
                    break
                await asyncio.sleep(_DOWN_RETRY_GAP_S)
                found = await self._probe(model, explain=False)
            if found is State.DOWN and model.unchecked:
                log.warning(
                    "could not check %s: all of Wakeful's connections are in use", model.name
                )
                return  # nothing was asked of the container: no reason to think it is down
            if found is State.DOWN:
                if await self._is_busy(model, asked):
                    log.info("model %s is slow to answer while serving: left awake", model.name)
                    return
                await self._explain(model)
            async with self._cond:
                if model.state is not State.AWAKE or found is State.AWAKE:
                    return  # all well, or it was put to sleep meanwhile: that state is newer
                if found is State.ASLEEP and model.inflight:
                    return  # cannot be: leave it to the requests running on it
                model.state = found
                self._cond.notify_all()
                hung = found is State.DOWN and model.progress_at is not None and model.inflight > 0
                if hung:
                    model.detail = model.detail or (
                        f"hung: it processed nothing for {_STALL_LIMIT_S / 60:.0f} minutes with "
                        "requests running"
                    )
                    model.hung_event.set()
        finally:
            model.reprobing = False
        if found is State.DOWN:
            self._event(model, "went_down", _down_detail(model))
            log.warning("awake model %s no longer answers: marked down", model.name)
        else:
            log.info("model %s was put to sleep outside Wakeful: marked asleep", model.name)

    async def _is_busy(self, model: ModelRuntime, asked: float) -> bool:
        """Is a model that did not answer merely too busy to?

        vLLM can leave /is_sleeping unanswered for half a minute while it works on a very large
        input. That is a timeout (a stopped container refuses the connection instead) on a model
        that has requests running, or finished one while we were asking. A request may rightly run
        for any length of time, so how long it has run says nothing: what counts is progress. The
        model is busy while its token total moves or requests finish, and hung once neither
        happened for ``_STALL_LIMIT_S``.
        """
        if not model.silent or not (model.inflight or model.last_used >= asked):
            return False
        tokens = await self._backend.activity(model.spec)
        now = time.monotonic()
        if model.progress_at is None or (tokens is not None and tokens != model.tokens_seen):
            model.progress_at, model.tokens_seen = now, tokens  # first look, or it moved
        else:
            model.progress_at = max(model.progress_at, model.finished_at)
        return now - model.progress_at < _STALL_LIMIT_S

    async def _recheck_asleep(self, model: ModelRuntime) -> None:
        """A model we think is asleep may have been stopped, or restarted (fresh, so awake)."""
        found = await self._probe(model)
        for _ in range(_DOWN_RETRIES):  # one missed answer is not a stopped container
            if found is not State.DOWN:
                break
            await asyncio.sleep(_DOWN_RETRY_GAP_S)
            found = await self._probe(model)
        if found is State.ASLEEP:
            return
        if found is State.DOWN and model.unchecked:
            log.warning("could not check %s: all of Wakeful's connections are in use", model.name)
            return  # nothing was asked of the container: no reason to think it is down
        async with self._cond:
            if model.state is not State.ASLEEP:
                return  # a request started waking it while we asked: its state is newer
            if found is State.DOWN:
                model.state = State.DOWN
                self._cond.notify_all()
            else:
                model.state = State.SLEEPING
        if found is State.DOWN:
            self._event(model, "went_down", _down_detail(model))
            log.warning("model %s is no longer reachable", model.name)
        else:
            self._event(model, "back_online", "awake")
            await self._go_to_sleep(model, "adopted")

    async def run_reaper(self) -> None:
        """Run ``reap_once`` forever."""
        while True:
            await asyncio.sleep(self.config.reaper_interval_s)
            try:
                await self.reap_once()
            except Exception:
                log.exception("reaper iteration failed")

    async def aclose(self) -> None:
        """Cancel outstanding background work."""
        for task in list(self._tasks):
            task.cancel()

    # ------------------------------------------------------------------- status
    def status(self) -> dict[str, ModelStatus]:
        """Live state and counters per model."""
        now = time.monotonic()
        out: dict[str, ModelStatus] = {}
        for name, m in self.models.items():
            idle = now - m.last_used
            counting_down = m.state is State.AWAKE and m.inflight == 0
            out[name] = ModelStatus(
                server=m.spec.server,
                container=m.spec.container,
                auto_restarts=m.restarts,
                held=m.held_now,
                resumed=m.resumed,
                state=m.shown_state,
                detail=m.detail if m.state is State.DOWN else None,
                priority=m.spec.priority,
                gpus=sorted(m.spec.gpus),
                inflight=m.inflight,
                waiting=m.waiting,
                idle_s=round(idle, 1),
                sleeps_after_s=m.spec.idle_seconds,
                sleeps_in_s=round(max(0.0, m.spec.idle_seconds - idle), 1)
                if counting_down
                else None,
                requests=m.requests,
                errors=m.errors,
                rejected=m.rejected,
                wakes=m.wakes,
                sleeps=m.sleeps,
                last_wake_s=round(m.last_wake_s, 2) if m.last_wake_s is not None else None,
                avg_wake_s=round(m.wake_total_s / m.wakes, 2) if m.wakes else None,
                waits=m.waits,
                avg_wait_s=round(m.wait_total_s / m.waits, 2) if m.waits else None,
                max_wait_s=round(m.wait_max_s, 2) if m.waits else None,
                prefix_cache_queried_tokens=m.cache_queried,
                prefix_cache_hit_tokens=m.cache_hits,
            )
        return out

    def snapshot(self, event_limit: int = 60) -> StatusOut:
        """Everything the dashboard shows live, in one call."""
        gpus: dict[str, GpuHolder | None] = {}
        now = time.monotonic()

        def holds(m: ModelRuntime) -> bool:
            return m.state in HOLDS_GPU or _is_loading(m, now)

        slots = sorted({s for m in self.models.values() for s in m.spec.gpu_slots})
        several_servers = len({server for server, _ in slots}) > 1
        for slot in slots:
            holder = next(
                (m for m in self.models.values() if slot in m.spec.gpu_slots and holds(m)),
                None,
            )
            server, number = slot
            key = f"{server} · GPU {number}" if several_servers else str(number)
            gpus[key] = GpuHolder(model=holder.name, state=holder.shown_state) if holder else None
        grouped: dict[str, list[ServerGpu]] = {}
        for server, number in slots:
            holder = next(
                (
                    m
                    for m in self.models.values()
                    if (server, number) in m.spec.gpu_slots and holds(m)
                ),
                None,
            )
            grouped.setdefault(server, []).append(
                ServerGpu(
                    gpu=number,
                    model=holder.name if holder else None,
                    state=holder.shown_state if holder else None,
                )
            )
        return StatusOut(
            uptime_s=round(time.time() - self.started_at),
            models=self.status(),
            gpus=gpus,
            servers=[ServerStatus(name=n, gpus=g) for n, g in sorted(grouped.items())],
            events=list(self.events)[-event_limit:][::-1],  # newest first
        )
