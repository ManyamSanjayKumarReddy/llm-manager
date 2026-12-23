"""The OpenAI-compatible endpoint that programs call with an API key.

A request that is stopped for a more important model (see ``preempt_after_s``) before its answer
began is not failed: it is held and run again once the model is awake again, for up to
``resume_hold_s``. Once the first bytes of an answer went out they cannot be taken back, so such a
request ends with an error, unless the admins let it be carried on (``continue_streams``, plain text
only) or let the answer be held back until it is complete (``buffer_streams``, for the streams that
cannot be carried on: a stop then runs the whole request again and the client never sees the first
attempt).
"""

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, cast

import anyio
import httpx
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from llm_manager.api.container import Container
from llm_manager.api.deps import ContainerDep, PrincipalDep
from llm_manager.core.errors import UnavailableError
from llm_manager.core.routing import for_server
from llm_manager.core.usage import JsonTail, SseUsage, TokenUsage, wants_stream_usage
from llm_manager.engine.continuation import EventSplitter, StreamContinuation
from llm_manager.engine.states import ModelRuntime
from llm_manager.services.api_keys import ApiPrincipal
from llm_manager.services.recorder import RequestRecord

router = APIRouter(prefix="/v1", tags=["openai-compatible"])

_BAD_GATEWAY = 502
_STOPPED = 503
_GATEWAY_FAILURES = frozenset({502, 503, 504})  # the container may be gone: check it
_HTTP_ERROR = 400
_RETRY_AFTER_STOPPED_S = 15
_STOPPED_MESSAGE = "stopped so a higher-priority model could use the GPU; retry shortly"
_HUNG_MESSAGE = "the model stopped responding while working on this request; send it again later"
_STOPPED_MID_MESSAGE = (
    "stopped so a higher-priority model could use the GPU after the answer had started, "
    "so it cannot be continued; send the request again"
)
_STOPPED_AGAIN_MESSAGE = (
    "stopped for a higher-priority model again and again before the answer was complete; "
    "send the request again later"
)
_BUFFER_LIMIT = 4 * 1024 * 1024  # a longer held-back answer is sent as it comes and cannot be rerun
_MAX_BUFFER_RETRIES = 3  # one held-back answer is run again at most this often
_KEEPALIVE = b": keep-alive\n\n"  # an SSE comment: clients ignore it, proxies see traffic
_KEEPALIVE_S = 10.0  # how often a held stream says it is still there
_POLL_S = 1.0  # a held request looks this often whether its client is still there


def _error_event(message: str, code: str = "model_unavailable") -> bytes:
    """An error as the last event of a stream whose status line was already sent."""
    error = {"message": message, "type": "llm_manager_error", "code": code}
    return f"data: {json.dumps({'error': error})}\n\ndata: [DONE]\n\n".encode()


class _StoppedError(Exception):
    """The model was asked to give up its running requests for a more important one."""


class _HungError(Exception):
    """The model was found hung: nothing more will come from it."""


class _GatewayError(Exception):
    """The model's server could not be reached (already logged)."""

    def __init__(self, message: str, code: str = "bad_gateway") -> None:
        super().__init__(message)
        self.message, self.code = message, code


class _Interruptible:
    """Awaits upstream work, but gives up when the model is asked to stop or is found hung."""

    def __init__(self, stop: asyncio.Event, hung: asyncio.Event) -> None:
        self._stop = asyncio.ensure_future(stop.wait())
        self._hung = asyncio.ensure_future(hung.wait())

    async def run[T](self, awaitable: Awaitable[T]) -> T:
        """Return the work's result. On a stop or a hang, cancel it and raise instead.

        The work is cancelled through an anyio scope, never ``Task.cancel()``: httpcore shields the
        closing of an answer against the first only. A ``Task.cancel()`` that landed there (the
        caller left just as the answer had been read) kept the connection for good, and enough of
        them filled the pool: no request got through.
        """
        scope = anyio.CancelScope()

        async def scoped() -> T | None:
            with scope:
                return await awaitable
            return None  # cancelled: nobody reads this

        work = asyncio.ensure_future(scoped())
        taken = False
        try:
            await asyncio.wait({work, self._stop, self._hung}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                raise _HungError if self._hung.done() else _StoppedError
            taken = True
            return cast("T", work.result())
        finally:
            if not taken:  # nobody will get the result: end the work, close what it opened
                scope.cancel()  # closes the upstream connection, so vLLM drops the request
                work.add_done_callback(_close_late_answer)

    def close(self) -> None:
        """Stop watching; call once the request is over."""
        self._stop.cancel()
        self._hung.cancel()


_closing: set[asyncio.Future[None]] = set()  # late answers being closed (kept from the GC)


def _close_late_answer(work: asyncio.Future[Any]) -> None:
    """The work was cancelled but finished anyway: close the answer it opened (its connection)."""
    if work.cancelled() or work.exception() is not None:
        return
    answer = work.result()
    if isinstance(answer, httpx.Response):
        closing = asyncio.ensure_future(answer.aclose())
        _closing.add(closing)
        closing.add_done_callback(_closing.discard)


@dataclass
class _Opened:
    """An upstream answer whose first bytes arrived: from here on the client can be answered."""

    upstream: httpx.Response
    chunks: AsyncIterator[bytes]
    first: bytes | None
    stop: _Interruptible
    is_event_stream: bool


class _Call:
    """One client request on its way to a model, from the first wait to the last byte."""

    def __init__(
        self,
        container: Container,
        principal: ApiPrincipal,
        model: ModelRuntime,
        path: str,
        body: dict[str, Any],
        stream_usage: bool | None,
        continuation: StreamContinuation | None = None,
        *,
        buffered: bool = False,
    ) -> None:
        self.container, self.principal, self.model, self.path = container, principal, model, path
        self.manager = container.manager
        self.body, self.stream_usage = body, stream_usage
        self.continuation = continuation  # set when a stopped stream may be carried on
        self.buffered = buffered  # a stream that cannot be carried on: hold it back until complete
        self.started = time.monotonic()
        self.queue_wait_ms = 0
        self.sent_at = self.started  # when the latest attempt went to the model
        self.restarted = False  # the answer is made of more than one attempt: it cannot be timed
        self.held = asyncio.Event()  # set when the request was first stopped and waits to run again
        self._released = True  # no slot yet
        self._recorded = False
        # Set once the answer's body began: from then on the body closes the upstream itself.
        self.answering = False

    def release(self, *, aborted: bool = False) -> None:
        """Give the model slot back (once)."""
        if not self._released:
            self._released = True
            self.manager.release(self.model, aborted=aborted)

    def record(
        self,
        status_code: int | None,
        usage: TokenUsage | None = None,
        timing: tuple[int | None, int | None] = (None, None),
    ) -> None:
        """Log the request (once)."""
        if self._recorded:
            return
        self._recorded = True
        cached = usage.cached_tokens if usage else None
        if cached is not None:
            self.model.reports_cached = True
        elif usage is not None and self.model.reports_cached:
            cached = 0  # vLLM leaves the figure out when nothing was cached
        self.container.recorder.record_request(
            RequestRecord(
                model=self.model.name,
                api_key_id=self.principal.id,
                status=status_code or _BAD_GATEWAY,
                duration_ms=int((time.monotonic() - self.started) * 1000),
                queue_wait_ms=self.queue_wait_ms,
                prompt_tokens=usage.prompt_tokens if usage else 0,
                completion_tokens=usage.completion_tokens if usage else 0,
                cached_tokens=cached,
                ttft_ms=timing[0],
                gen_ms=timing[1],
            )
        )

    def finish(
        self,
        status_code: int | None,
        usage: TokenUsage | None = None,
        *,
        aborted: bool = False,
        timing: tuple[int | None, int | None] = (None, None),
    ) -> None:
        """Release the model slot and log the request, exactly once."""
        self.release(aborted=aborted)
        self.record(status_code, usage, timing)

    async def open(self, timeout_s: float | None = None, *, count: bool = True) -> _Opened:
        """One attempt: wait for the model, send the request and wait for the first bytes.

        Raises ``UnavailableError`` (no slot taken), ``_StoppedError`` (stopped before any byte came
        back; the slot is given back) or ``_GatewayError`` (the model's server was not reached).
        """
        model = self.model
        await self.manager.acquire(model.name, timeout_s)  # waits for the model to be awake
        self._released = False
        self.queue_wait_ms = int((time.monotonic() - self.started) * 1000)
        stop = _Interruptible(model.preempt_event, model.hung_event)
        upstream: httpx.Response | None = None
        try:
            headers = {"Content-Type": "application/json"}
            if model.spec.backend_key:
                headers["Authorization"] = f"Bearer {model.spec.backend_key}"
            http = self.container.http
            self.sent_at = time.monotonic()
            upstream = await stop.run(
                http.send(
                    http.build_request(
                        "POST",
                        f"{model.spec.url.rstrip('/')}/v1/{self.path}",
                        json=self.body,
                        headers=headers,
                        extensions=for_server(model.spec.server),
                    ),
                    stream=True,
                )
            )
            chunks = upstream.aiter_raw().__aiter__()
            first: bytes | None
            try:  # the first bytes decide: until they are here the client has seen nothing
                first = await stop.run(anext(chunks))
            except StopAsyncIteration:
                first = None
        except _StoppedError:
            await self._close(stop, upstream)
            self.release(aborted=True)
            raise
        except _HungError as exc:
            await self._close(stop, upstream)
            self.finish(None, aborted=True)
            self.manager.record_result(model, None)
            raise _GatewayError(_HUNG_MESSAGE) from exc
        except httpx.HTTPError as exc:
            await self._close(stop, upstream)
            self.finish(None, aborted=True)
            self.manager.record_result(model, None)
            self.manager.suspect(model)
            raise _GatewayError(f"backend error: {exc}") from exc
        except BaseException:
            await self._close(stop, upstream)
            self.finish(None, aborted=True)  # never leave the slot taken, e.g. on shutdown
            raise
        if count:
            self.manager.record_result(model, upstream.status_code)
        if upstream.status_code in _GATEWAY_FAILURES:  # a proxy in front of a dead container
            self.manager.suspect(model)
        return _Opened(
            upstream,
            chunks,
            first,
            stop,
            upstream.headers.get("content-type", "").startswith("text/event-stream"),
        )

    @staticmethod
    async def _close(stop: _Interruptible, upstream: httpx.Response | None) -> None:
        stop.close()
        if upstream is not None:
            with contextlib.suppress(Exception):
                await upstream.aclose()

    async def open_or_hold(self, *, count: bool = True, stopped: bool = False) -> _Opened:
        """``open``, and when the model is stopped for a more important one, wait and try again.

        The request is held for at most ``resume_hold_s`` from the first stop (0 turns this off).
        Raises ``_StoppedError`` when that time ran out or holding is off, ``UnavailableError`` when
        the model could not be reached in time or is down. ``stopped``: the request was stopped
        already (a stream carried on), so the hold starts now.
        """
        hold_s = self.manager.config.resume_hold_s
        held_at: float | None = None
        resumed = False
        if stopped:
            held_at = time.monotonic()
            self.manager.hold_begin(self.model)
            self.held.set()
        try:
            while True:
                budget = None if held_at is None else max(0.0, held_at + hold_s - time.monotonic())
                try:
                    opened = await self.open(budget, count=count)
                except _StoppedError:
                    if hold_s <= 0 or (
                        held_at is not None and time.monotonic() >= held_at + hold_s
                    ):
                        raise
                    if held_at is None:
                        held_at = time.monotonic()
                        self.manager.hold_begin(self.model)
                        self.held.set()
                    continue
                resumed = held_at is not None
                return opened
        finally:
            if held_at is not None:
                self.manager.hold_end(self.model, time.monotonic() - held_at, resumed)

    def refuse(self, error: BaseException, usage: TokenUsage | None = None) -> UnavailableError:
        """The client's answer when the request could not be started. Logged as turned away.

        ``usage``: what a stream already gave the client before it was stopped for good.
        """
        self.queue_wait_ms = int((time.monotonic() - self.started) * 1000)  # all of it was waiting
        self.record(_STOPPED, usage)
        if isinstance(error, _StoppedError):
            self.manager.record_result(self.model, _STOPPED)
            return UnavailableError(_STOPPED_MESSAGE, _RETRY_AFTER_STOPPED_S)
        if isinstance(error, UnavailableError):
            return error
        raise error

    @staticmethod
    async def _drain(
        first: bytes | None,
        chunks: AsyncIterator[bytes],
        stop: _Interruptible,
        box: list[bytes],
    ) -> bool:
        """Read an answer into ``box``. True: all of it is there. False: it grew past the limit.

        Raises ``_StoppedError`` when the model is stopped first; ``box`` then holds what had come.
        """
        size = 0
        if first:
            box.append(first)
            size = len(first)
        while size <= _BUFFER_LIMIT:
            try:
                chunk = await stop.run(anext(chunks))
            except StopAsyncIteration:
                return True
            box.append(chunk)
            size += len(chunk)
        return False

    async def relay(self, opened: _Opened) -> AsyncGenerator[bytes, None]:
        """Pass the answer on to the client; the slot is held until the last byte is sent.

        A stream that is stopped after its first bytes cannot be taken back. When the company allows
        it and the request is plain text, it is carried on instead: the model is asked to continue
        from the text already sent, and the new stream is spliced onto the old one (see
        ``engine/continuation.py``).

        A stream that cannot be carried on may be held back instead (``buffered``): nothing of it
        goes to the client until it is complete, so a stop just runs the whole request again.
        """
        self.answering = True
        upstream, chunks, stop = opened.upstream, opened.chunks, opened.stop
        events = SseUsage(strip=self.stream_usage is False) if opened.is_event_stream else None
        carry = self.continuation if opened.is_event_stream else None
        splitter = EventSplitter() if carry is not None else None
        tail = JsonTail()
        final = upstream.status_code
        broke = False  # the answer did not reach its end
        completed = False
        pending = opened.first
        buffering = self.buffered and opened.is_event_stream and final < _HTTP_ERROR
        drained = False  # all of the answer is in ``pending``: there is nothing more to read
        retries = 0
        try:
            while True:
                chunk: bytes | None = None
                restart: dict[str, Any] | None = None  # the request to send again, after a stop
                if buffering:
                    box: list[bytes] = []
                    job: asyncio.Future[bool] = asyncio.ensure_future(
                        self._drain(pending, chunks, stop, box)
                    )
                    try:
                        while not job.done():
                            await asyncio.wait({job}, timeout=_KEEPALIVE_S)
                            if not job.done():
                                yield _KEEPALIVE  # "still here" while the answer is collected
                    finally:
                        if not job.done():  # the client left meanwhile
                            job.cancel()
                    try:
                        drained = job.result()
                        pending, buffering = b"".join(box), False  # now sent like any answer
                    except _HungError:
                        final, broke = _BAD_GATEWAY, True
                        yield _error_event(_HUNG_MESSAGE, "bad_gateway")
                        break
                    except _StoppedError:
                        collected = b"".join(box)
                        if collected.rstrip().endswith(b"data: [DONE]"):  # only the end was missing
                            pending, drained, buffering = collected, True, False
                        elif retries >= _MAX_BUFFER_RETRIES:
                            final, broke = _STOPPED, True
                            yield _error_event(_STOPPED_AGAIN_MESSAGE)
                            break
                        else:
                            retries += 1
                            restart = self.body  # nothing reached the client: same request again
                    if restart is None:
                        continue
                elif pending is not None:
                    chunk, pending = pending, None
                elif drained:
                    break
                else:
                    try:
                        chunk = await stop.run(anext(chunks))
                    except StopAsyncIteration:
                        break
                    except _HungError:
                        final, broke = _BAD_GATEWAY, True
                        if not opened.is_event_stream:
                            raise  # half a JSON answer must not look like a whole one
                        yield _error_event(_HUNG_MESSAGE, "bad_gateway")
                        break
                    except _StoppedError:  # bytes went out already
                        if carry is not None and carry.finished:  # only the last event is missing
                            yield b"data: [DONE]\n\n"
                            break
                        if (
                            carry is None
                            or not carry.usable()
                            or (restart := carry.next_body()) is None
                        ):
                            final, broke = _STOPPED, True  # this cannot be taken back: say so
                            if opened.is_event_stream:
                                yield _error_event(_STOPPED_MID_MESSAGE)
                            break
                        carry.begin()
                        splitter = EventSplitter()  # a half event that never reached the client
                if restart is not None:
                    self.restarted = True
                    await self._close(stop, upstream)
                    self.release(aborted=True)
                    self.body = restart
                    task: asyncio.Future[_Opened] = asyncio.ensure_future(
                        self.open_or_hold(count=False, stopped=True)
                    )
                    try:
                        while not task.done():
                            await asyncio.wait({task}, timeout=_KEEPALIVE_S)
                            if not task.done():
                                yield _KEEPALIVE
                    finally:
                        if not task.done():  # the client left meanwhile
                            _drop(task, self)
                    try:
                        again = task.result()
                    except (UnavailableError, _StoppedError) as error:
                        final, broke = _STOPPED, True
                        yield _error_event(
                            str(self.refuse(error, events.best() if events else None))
                        )
                        break
                    except _GatewayError as error:
                        final, broke = _BAD_GATEWAY, True
                        yield _error_event(error.message, error.code)
                        break
                    upstream, chunks, stop, pending = (
                        again.upstream,
                        again.chunks,
                        again.stop,
                        again.first,
                    )
                    if upstream.status_code >= _HTTP_ERROR:
                        final, broke = upstream.status_code, True
                        what = (
                            "the answer was carried on"
                            if carry is not None and carry.continued
                            else "the request was run again"
                        )
                        yield _error_event(
                            f"The model answered with an error (HTTP {final}) when {what}.",
                            "bad_gateway",
                        )
                        break
                    continue
                if chunk is None:  # pragma: no cover - every path that leaves it unset moved on
                    continue
                if carry is not None and splitter is not None and events is not None:
                    for event in splitter.feed(chunk):
                        out = carry.rewrite(event) if carry.continued else event
                        if out is None:
                            continue
                        carry.observe(out)
                        if sent := events.feed(out + b"\n\n"):
                            yield sent
                elif events is None:
                    tail.feed(chunk)
                    yield chunk
                elif out := events.feed(chunk):
                    yield out
            completed = not broke
            if splitter is not None and (left := splitter.rest()):
                yield left
            if events is not None and completed and (rest := events.finish()):
                yield rest
        finally:
            stop.close()
            await upstream.aclose()
            usage = events.best() if events is not None else tail.usage()
            timing: tuple[int | None, int | None] = (None, None)
            # Only a stream that came from one attempt, as it was made, says how fast the model is.
            if events is not None and final < _HTTP_ERROR and not (self.buffered or self.restarted):
                first_ms, gen_ms = events.timing(self.sent_at)
                # The speed needs every counted token to have gone by: not cut off, none hidden.
                whole = completed and self.body.get("include_reasoning") is not False
                timing = (first_ms, gen_ms if whole else None)
            self.finish(final, usage, aborted=not completed, timing=timing)


async def _discard(call: _Call, opened: _Opened) -> None:
    """Nobody will read this answer (the client left): close it and give the slot back."""
    await call._close(opened.stop, opened.upstream)
    call.finish(opened.upstream.status_code, aborted=True)


def _drop(task: asyncio.Future[_Opened], call: _Call) -> None:
    """Nobody wants the task's result any more: stop it, and free what it already took."""

    def free(done: asyncio.Future[_Opened]) -> None:
        if not done.cancelled() and done.exception() is None:
            asyncio.ensure_future(_discard(call, done.result()))  # noqa: RUF006

    if task.done():
        free(task)
    else:
        task.cancel()
        task.add_done_callback(free)


async def _held_stream(call: _Call, task: asyncio.Future[_Opened]) -> AsyncGenerator[bytes, None]:
    """A stream stopped before its first byte: say "still here" until it runs, then pass it on."""
    call.answering = True
    consumed = False
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=_KEEPALIVE_S)
            if not task.done():
                yield _KEEPALIVE
        try:
            opened = task.result()
        except (UnavailableError, _StoppedError) as error:
            yield _error_event(str(call.refuse(error)))
            return
        except _GatewayError as error:  # the model's server could not be reached
            yield _error_event(error.message, error.code)
            return
        consumed = True
        if opened.upstream.status_code >= _HTTP_ERROR:  # the status line said 200 long ago
            await call._close(opened.stop, opened.upstream)
            call.finish(opened.upstream.status_code)
            yield _error_event(
                f"The model answered with an error (HTTP {opened.upstream.status_code}) "
                "after the request had been held.",
                "bad_gateway",
            )
            return
        async for chunk in call.relay(opened):
            yield chunk
    finally:
        if not consumed:
            _drop(task, call)


class _Answer(StreamingResponse):
    """A streamed answer that frees the model's connection and slot however the client goes away.

    When the client left before the answer began (a long request that outlived the caller's
    timeout), Starlette never starts the body, so its ``finally`` never runs, not even when it is
    garbage collected. Each such answer kept one connection to the models for good: on 2026-12-21
    all 100 were taken, every health check timed out and every model was marked down.
    """

    def __init__(
        self,
        body: AsyncGenerator[bytes, None],
        call: _Call,
        abandon: Callable[[], Awaitable[None]],
        **kwargs: Any,
    ) -> None:
        super().__init__(body, **kwargs)
        self._body, self._call, self._abandon = body, call, abandon

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                if self._call.answering:
                    await self._body.aclose()  # its own cleanup runs now, not whenever GC gets it
                else:
                    await self._abandon()  # never started: close what it would have closed


async def _settle(
    task: asyncio.Future[_Opened], call: _Call, request: Request, *, stream: bool
) -> bool:
    """Wait for the first attempt (or the whole hold). False: a stream got stopped and is held."""
    first_stop: asyncio.Future[Any] | None = (
        asyncio.ensure_future(call.held.wait()) if stream else None
    )
    try:
        while True:
            waiting: set[asyncio.Future[Any]] = {task}
            if first_stop is not None:
                waiting.add(first_stop)
            await asyncio.wait(
                waiting,
                timeout=_POLL_S,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if task.done():
                return True
            if first_stop is not None and first_stop.done():
                return False
            if (
                call.held.is_set() and await request.is_disconnected()
            ):  # a held request nobody waits for
                raise HTTPException(499, "the client closed the request")
    finally:
        if first_stop is not None:
            first_stop.cancel()


@router.get("/models")
async def list_models(principal: PrincipalDep, container: ContainerDep) -> dict[str, Any]:
    """The models this key may use. Does not wake anything."""
    return {
        "object": "list",
        "data": [
            {"id": name, "object": "model", "owned_by": "llm-manager"}
            for name in container.manager.models
            if principal.may_use(name)
        ],
    }


async def _read_body(request: Request) -> tuple[dict[str, Any], str]:
    try:
        body = await request.json()
        name = body["model"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "body must be JSON with a 'model'"
        ) from None
    if not isinstance(body, dict) or not isinstance(name, str):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "body must be JSON with a 'model'")
    return body, name


@router.post("/{path:path}")
async def proxy(
    path: str, request: Request, principal: PrincipalDep, container: ContainerDep
) -> StreamingResponse:
    """Forward a request to the model, waking it first if it is asleep."""
    container.api_keys.enforce_rate_limit(principal)
    body, name = await _read_body(request)
    stream_usage = wants_stream_usage(path, body)  # ask vLLM to report tokens for streams too
    manager = container.manager
    model = manager.resolve(name)  # 404 for unknown models
    if not principal.may_use(model.name):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "this API key may not use that model")

    body["model"] = model.served_name
    config = manager.config
    streaming = body.get("stream") is True
    can_carry_on = StreamContinuation.allowed(path, body)
    carry = (
        StreamContinuation(path, body)
        if config.continue_streams and config.resume_hold_s > 0 and can_carry_on
        else None
    )
    buffered = streaming and config.buffer_streams and config.resume_hold_s > 0 and not can_carry_on
    call = _Call(container, principal, model, path, body, stream_usage, carry, buffered=buffered)
    task: asyncio.Future[_Opened] = asyncio.ensure_future(call.open_or_hold())
    try:
        settled = await _settle(task, call, request, stream=streaming)
    except BaseException:  # the client left, or the server is shutting down
        _drop(task, call)
        raise
    if not settled:  # stopped before its first byte: answer now, and keep the connection alive

        async def drop_held() -> None:
            _drop(task, call)

        return _Answer(_held_stream(call, task), call, drop_held, media_type="text/event-stream")
    try:
        opened = task.result()
    except (UnavailableError, _StoppedError) as error:
        raise call.refuse(error) from None
    except _GatewayError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error.message) from error
    return _Answer(
        call.relay(opened),
        call,
        lambda: _discard(call, opened),
        status_code=opened.upstream.status_code,
        media_type=opened.upstream.headers.get("content-type"),
    )
