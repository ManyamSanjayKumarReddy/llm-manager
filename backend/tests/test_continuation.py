"""Carrying on a stream that was stopped half way (the splice rules, without a server)."""

import json
from typing import Any

import pytest

from llm_manager.engine.continuation import MAX_CONTINUATIONS, EventSplitter, StreamContinuation

CHAT: dict[str, Any] = {
    "model": "low",
    "stream": True,
    "messages": [{"role": "user", "content": "hi"}],
    "max_tokens": 10,
}
COMPLETION: dict[str, Any] = {"model": "low", "stream": True, "prompt": "Once", "max_tokens": 10}


def chat(
    content: str | None = None,
    *,
    role: bool = False,
    finish: str | None = None,
    ident: str = "A",
    **delta: Any,
) -> bytes:
    delta = {
        **({"role": "assistant"} if role else {}),
        **({"content": content} if content is not None else {}),
        **delta,
    }
    event = {
        "id": ident,
        "created": 1,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return b"data: " + json.dumps(event).encode()


def text(piece: str, ident: str = "A") -> bytes:
    return (
        b"data: "
        + json.dumps({"id": ident, "created": 1, "choices": [{"index": 0, "text": piece}]}).encode()
    )


def body_of(carry: StreamContinuation) -> dict[str, Any]:
    body = carry.next_body()
    assert body is not None
    return body


def rewritten(carry: StreamContinuation, event: bytes) -> dict[str, Any]:
    out = carry.rewrite(event)
    assert out is not None
    return json.loads(out[len(b"data: ") :])  # type: ignore[no-any-return]


def fed(path: str, body: dict[str, Any], *events: bytes) -> StreamContinuation:
    carry = StreamContinuation(path, body)
    for event in events:
        carry.observe(event)
    return carry


def test_only_plain_text_streams_may_be_carried_on() -> None:
    assert StreamContinuation.allowed("chat/completions", CHAT)
    assert StreamContinuation.allowed("completions", COMPLETION)
    assert not StreamContinuation.allowed("chat/completions", {**CHAT, "stream": False})
    assert not StreamContinuation.allowed("embeddings", CHAT)
    assert not StreamContinuation.allowed("completions", {**COMPLETION, "prompt": ["a", "b"]})
    extras: tuple[dict[str, Any], ...] = (
        {"tools": [{}]},
        {"n": 2},
        {"seed": 7},
        {"logprobs": True},
        {"response_format": {"type": "json_object"}},
        {"guided_json": {}},
        {"tool_choice": "auto"},
        {"continue_final_message": True},
    )
    for extra in extras:
        assert not StreamContinuation.allowed("chat/completions", {**CHAT, **extra}), extra
    assert StreamContinuation.allowed(
        "chat/completions", {**CHAT, "n": 1, "seed": None, "logprobs": False}
    )


def test_events_are_cut_at_blank_lines_even_when_they_arrive_in_pieces() -> None:
    splitter = EventSplitter()
    assert splitter.feed(b"data: 1\n\ndata: 2\r\n\r\nda") == [b"data: 1", b"data: 2"]
    assert splitter.feed(b"ta: 3\n\n") == [b"data: 3"]
    assert splitter.feed(b"data: half") == []
    assert splitter.rest() == b"data: half"


def test_the_text_sent_so_far_becomes_the_start_of_the_assistants_answer() -> None:
    carry = fed("chat/completions", CHAT, chat(role=True, content=""), chat("Hel"), chat("lo "))
    assert carry.usable()
    assert carry.tokens == 2
    body = body_of(carry)
    assert body["messages"] == [*CHAT["messages"], {"role": "assistant", "content": "Hello "}]
    assert body["continue_final_message"] is True
    assert body["add_generation_prompt"] is False
    assert body["max_tokens"] == 8  # what was sent counts against the limit
    assert CHAT["max_tokens"] == 10
    assert "continue_final_message" not in CHAT


def test_a_completion_continues_by_adding_the_text_to_the_prompt() -> None:
    carry = fed("completions", COMPLETION, text(" upon"), text(" a time"))
    body = body_of(carry)
    assert body["prompt"] == "Once upon a time"
    assert body["max_tokens"] == 8
    assert "messages" not in body


def test_nothing_is_continued_without_text_or_without_room_or_after_the_end() -> None:
    assert not fed(
        "chat/completions", CHAT, chat(role=True, content="")
    ).usable()  # nothing was sent yet
    three = fed("chat/completions", CHAT, chat("a"), chat("b"), chat("c"))
    assert body_of(three)["max_tokens"] == 7
    used_up = fed("chat/completions", {**CHAT, "max_tokens": 2}, chat("a"), chat("b"))
    assert used_up.next_body() is None  # the limit was reached anyway
    done = fed("chat/completions", CHAT, chat("a"), chat("", finish="stop"))
    assert done.finished
    assert not done.usable()


@pytest.mark.parametrize(
    "odd",
    [
        chat("x", tool_calls=[{"index": 0}]),
        chat("x", reasoning_content="hmm"),
        chat("x", function_call={"name": "f"}),
    ],
)
def test_an_answer_with_more_than_text_is_not_continued(odd: bytes) -> None:
    carry = fed("chat/completions", CHAT, chat("a"), odd)
    assert carry.broken
    assert not carry.usable()


def test_two_answers_or_log_probabilities_in_one_stream_are_not_continued() -> None:
    two = (
        b"data: "
        + json.dumps(
            {
                "id": "A",
                "choices": [
                    {"index": 0, "delta": {"content": "a"}},
                    {"index": 1, "delta": {"content": "b"}},
                ],
            }
        ).encode()
    )
    assert fed("chat/completions", CHAT, two).broken
    with_logprobs = (
        b"data: "
        + json.dumps(
            {
                "id": "A",
                "choices": [{"index": 0, "delta": {"content": "a"}, "logprobs": {"content": []}}],
            }
        ).encode()
    )
    assert fed("chat/completions", CHAT, with_logprobs).broken


def test_a_stream_is_carried_on_only_a_few_times() -> None:
    carry = fed("chat/completions", CHAT, chat("a"))
    for _ in range(MAX_CONTINUATIONS):
        assert carry.usable()
        carry.begin()
    assert not carry.usable()


def test_the_carried_on_stream_looks_like_part_of_the_first_one() -> None:
    carry = fed("chat/completions", CHAT, chat(role=True, content=""), chat("Hel"), chat("lo "))
    carry.begin()
    assert (
        carry.rewrite(chat(role=True, content="", ident="B")) is None
    )  # the client has its role event already
    kept = rewritten(carry, chat("wor", ident="B"))
    assert kept["id"] == "A"
    assert kept["created"] == 1
    assert kept["choices"][0]["delta"] == {"content": "wor"}
    assert carry.rewrite(b"data: [DONE]") == b"data: [DONE]"
    assert (
        carry.rewrite(chat(role=True, content="x", ident="B")) is not None
    )  # only the empty opener goes


def test_the_carried_on_stream_reports_the_usage_of_the_whole_answer() -> None:
    carry = fed(
        "chat/completions", CHAT, chat("Hel"), chat("lo ")
    )  # 2 tokens sent; the prompt had 5
    carry.begin()
    usage = (
        b"data: "
        + json.dumps(
            {
                "id": "B",
                "choices": [],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
            }
        ).encode()
    )
    seen = rewritten(carry, usage)["usage"]
    assert seen == {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10}
