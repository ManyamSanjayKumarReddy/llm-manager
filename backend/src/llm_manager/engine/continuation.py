"""Carrying on a streamed answer that was stopped half way.

When a model is stopped for a more important one after it had already sent part of an answer, the
client cannot simply be given the same request again: it would get the start of the answer twice.
What works is to remember the text that went out and ask the model to continue from exactly there
(vLLM's ``continue_final_message`` for chat, the text appended to the prompt for plain completions),
then splice the new stream onto the old one so the client sees one answer with a pause in it.

This is only done for plain text answers. Anything that carries state a restart would lose (tool
calls, reasoning, structured output, log-probabilities, several answers, a fixed seed) is not
continued and the client is told to ask again. The continuation is a coherent carry-on, not the same
tokens an uninterrupted run would have produced.

Nothing here keeps anything beyond the one request in flight, and nothing is written anywhere.
"""

import copy
import json
from typing import Any

MAX_TEXT_BYTES = 1024 * 1024  # an answer longer than this is no longer continued
MAX_CONTINUATIONS = 3  # one request is carried on at most this often
_REFUSED_KEYS = (
    "tools",
    "tool_choice",
    "functions",
    "function_call",
    "parallel_tool_calls",
    "top_logprobs",
    "seed",
    "response_format",
    "guided_json",
    "guided_regex",
    "guided_choice",
    "guided_grammar",
    "guided_decoding_backend",
    "structured_outputs",
    "continue_final_message",
    "add_generation_prompt",
    "suffix",
    "echo",
    "prompt_logprobs",
)
_CHAT_DELTA_KEYS = frozenset(
    {"role", "content"}
)  # any other key (tool_calls, reasoning_content, ...) is not plain text


class EventSplitter:
    """Cuts a stream of bytes into server-sent events (separated by a blank line)."""

    def __init__(self) -> None:
        self._buffer = b""

    def feed(self, chunk: bytes) -> list[bytes]:
        """The events completed by ``chunk``, without their trailing blank line."""
        self._buffer = (self._buffer + chunk).replace(b"\r\n", b"\n")
        events = self._buffer.split(b"\n\n")
        self._buffer = events.pop()
        return events

    def rest(self) -> bytes:
        """What is left when the stream ends: an event that was never finished."""
        rest, self._buffer = self._buffer, b""
        return rest


def _data(event: bytes) -> tuple[list[bytes], dict[str, Any] | None]:
    """The lines of an event and its decoded ``data:`` payload (None: no payload, or not JSON)."""
    lines = event.split(b"\n")
    for line in lines:
        if line.startswith(b"data:"):
            payload = line[5:].strip()
            if payload == b"[DONE]":
                return lines, None
            try:
                value = json.loads(payload)
            except ValueError:
                return lines, None
            return lines, value if isinstance(value, dict) else None
    return lines, None


class StreamContinuation:
    """What carrying on a stream needs: the request, the text sent so far, and the splice rules."""

    def __init__(self, path: str, body: dict[str, Any]) -> None:
        self.chat = path == "chat/completions"
        self._body = copy.deepcopy(body)  # the request as the model first got it
        self._text: list[str] = []
        self._size = 0
        self.tokens = 0  # events that carried text: the closest count of tokens sent we have
        self._ident: tuple[Any, Any] | None = (
            None  # the id and creation time the client was first given
        )
        self.finished = False  # the model said it was done
        self.broken = False  # something showed up that cannot be carried on
        self.continued = 0  # how many times the stream was carried on
        self._carried = 0  # tokens that were part of the prompt of the current stream
        self._dropped_role = False

    @staticmethod
    def allowed(path: str, body: dict[str, Any]) -> bool:
        """Can a stream for this request be carried on at all?"""
        if body.get("stream") is not True:
            return False
        if path == "chat/completions":
            if not isinstance(body.get("messages"), list):
                return False
        elif path == "completions":
            if not isinstance(body.get("prompt"), str) or body.get("best_of") not in (None, 1):
                return False
        else:
            return False
        if body.get("n") not in (None, 1) or body.get("logprobs") not in (None, False, 0):
            return False
        return all(body.get(key) in (None, False) for key in _REFUSED_KEYS)

    def usable(self) -> bool:
        """Can the stream be carried on right now?"""
        return (
            not (self.broken or self.finished)
            and self.continued < MAX_CONTINUATIONS
            and bool(self._text)
        )

    def observe(self, event: bytes) -> None:
        """Note what an event the client is about to get contains."""
        _, payload = _data(event)
        if payload is None:
            return
        if self._ident is None and "id" in payload:
            self._ident = (payload.get("id"), payload.get("created"))
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            return  # the usage event at the end
        if len(choices) > 1 or not isinstance(choices[0], dict):
            self.broken = True
            return
        choice = choices[0]
        if choice.get("logprobs") is not None:
            self.broken = True
        if self.chat:
            delta = choice.get("delta")
            if not isinstance(delta, dict) or any(
                k not in _CHAT_DELTA_KEYS and delta[k] is not None for k in delta
            ):
                self.broken = True
                return
            text = delta.get("content")
        else:
            text = choice.get("text")
        if isinstance(text, str) and text:
            self._text.append(text)
            self._size += len(text.encode())
            self.tokens += 1
            if self._size > MAX_TEXT_BYTES:
                self.broken = True
        if choice.get("finish_reason"):
            self.finished = True

    def next_body(self) -> dict[str, Any] | None:
        """The request that makes the model carry on, or None when the answer had no room left."""
        body = copy.deepcopy(self._body)
        partial = "".join(self._text)
        for key in ("max_tokens", "max_completion_tokens"):
            if isinstance(body.get(key), int) and not isinstance(body[key], bool):
                body[key] -= self.tokens
                if body[key] <= 0:
                    return None
        if self.chat:
            body["messages"] = [*body["messages"], {"role": "assistant", "content": partial}]
            body["continue_final_message"] = True
            body["add_generation_prompt"] = False
        else:
            body["prompt"] = body["prompt"] + partial
        return body

    def begin(self) -> None:
        """The stream is about to be carried on with a new request."""
        self.continued += 1
        self._carried = self.tokens
        self._dropped_role = False

    def rewrite(self, event: bytes) -> bytes | None:
        """An event of the carried-on stream, made to look like the first's. None: leave it out."""
        lines, payload = _data(event)
        if payload is None:
            return event
        choices = payload.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            delta = choices[0].get("delta")
            if (
                self.chat
                and not self._dropped_role
                and isinstance(delta, dict)
                and "role" in delta
                and not delta.get("content")
                and not choices[0].get("finish_reason")
            ):
                self._dropped_role = True  # the client got its role event from the first stream
                return None
        if self._ident is not None:
            payload["id"], payload["created"] = self._ident
        usage = payload.get("usage")
        if isinstance(usage, dict) and isinstance(usage.get("prompt_tokens"), int):
            # the new request's prompt held the text already sent: it was answer, not prompt
            usage["prompt_tokens"] = max(0, usage["prompt_tokens"] - self._carried)
            if isinstance(usage.get("completion_tokens"), int):
                usage["completion_tokens"] += self._carried
            if isinstance(usage.get("total_tokens"), int):
                usage["total_tokens"] = usage["prompt_tokens"] + usage.get("completion_tokens", 0)
        text = json.dumps(payload).encode()
        return b"\n".join(b"data: " + text if line.startswith(b"data:") else line for line in lines)
