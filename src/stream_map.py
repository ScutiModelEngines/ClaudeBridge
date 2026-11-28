"""State machine that turns Codex stream events into Anthropic stream events."""
from __future__ import annotations

import json
import uuid
from typing import Any

from src.errors import BridgeError, upstream_error
from src.reasoning import wrap

Event = tuple[str, dict[str, Any]]
SUMMARY_SIGNATURE = "ccb1-summary"  # marks a thinking block of this bridge; no real signature exists


class StreamTranslator:
    """Feed Codex events in; get Anthropic events out. Also keeps the full message for non-stream calls."""

    def __init__(self, model: str, tool_names: dict[str, str], replay: bool = False) -> None:
        self.names = tool_names
        self.replay = replay  # hand the encrypted reasoning to the client
        self.done = False
        self.error: BridgeError | None = None
        self.message: dict[str, Any] = {
            "id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant", "model": model, "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 0, "output_tokens": 0}}
        self._text: list[str] | None = None  # parts of the open text block
        # The open thinking block, which holds the reasoning summary: its parts and the number of the last one.
        self._thought: list[str] | None = None
        self._part: object = None
        # The open tool_use block: the Codex item id and the argument parts already sent. Codex sends the items
        # of an answer one after another, so one open call is enough.
        self._call: tuple[str | None, list[str]] | None = None

    def start(self) -> list[Event]:
        return [("message_start", {"type": "message_start", "message": {**self.message, "content": []}})]

    def feed(self, event: dict[str, Any]) -> list[Event]:
        if self.done:
            return []
        kind = event.get("type")
        if kind == "response.output_text.delta":
            return self._delta(event.get("delta") or "")
        if kind == "response.reasoning_summary_text.delta":
            return self._summary(event.get("summary_index"), event.get("delta") or "")
        if kind == "response.output_item.added":
            return self._added(event.get("item") or {})
        if kind == "response.function_call_arguments.delta":
            return self._argument(event.get("item_id"), event.get("delta") or "")
        if kind == "response.output_item.done":
            return self._item(event.get("item") or {})
        if kind in ("response.completed", "response.incomplete"):
            return self._finish(event.get("response") or {}, kind == "response.incomplete")
        if kind in ("response.failed", "error"):
            detail = (event.get("response") or {}).get("error") or event.get("error") or event
            return self.fail(upstream_error(502, str(detail.get("code") or ""),
                                            str(detail.get("message") or "The model service failed."),
                                            resets_at=detail.get("resets_at")))
        return []

    def end(self) -> list[Event]:
        """Call when the upstream stream closes."""
        return [] if self.done else self.fail(BridgeError(502, "The model stream ended early."))

    def fail(self, error: BridgeError) -> list[Event]:
        """Finish the message with an error event."""
        self.done, self.error = True, error
        return [("error", error.body())]

    def result(self) -> dict[str, Any]:
        """The complete message of a finished stream."""
        self.end()
        if self.error:
            raise self.error
        return self.message

    def _delta(self, text: str) -> list[Event]:
        if not text:
            return []
        events = []
        if self._text is None:
            events = self._close()
            self._text = []
            events.append(self._open({"type": "text", "text": ""}))
        self._text.append(text)
        events.append(self._block_delta({"type": "text_delta", "text": text}))
        return events

    def _item(self, item: dict[str, Any]) -> list[Event]:
        if item.get("type") == "message":
            events = []
            if self._text is None:  # no deltas arrived: take the text from the finished item
                events = self._delta("".join(part.get("text") or part.get("refusal") or ""
                                             for part in item.get("content") or []))
            return events + self._close_text()
        if item.get("type") == "reasoning":
            events = self._close_thought()
            if self.replay and item.get("encrypted_content"):
                block = wrap(self.message["model"], item["encrypted_content"])
                events += self._close() + [self._open(block), self._stop()]
            return events
        if item.get("type") != "function_call":
            return []
        events = []
        if self._call is None or self._call[0] != item.get("id"):  # the call was not announced before
            events = self._start_call(item)
        raw = item.get("arguments") or "{}"
        sent = "".join(self._call[1])
        if raw.startswith(sent):
            events += self._send_argument(raw[len(sent):])
        return events + self._close_call(raw)

    def _summary(self, part: object, text: str) -> list[Event]:
        """Grow the thinking block. The backend sends the summary in parts: each starts a new paragraph."""
        if not text:
            return []
        events = []
        if self._thought is None:
            events = self._close()
            self._thought = []
            events.append(self._open({"type": "thinking", "thinking": "", "signature": ""}))
        elif part != self._part:
            text = f"\n\n{text}"
        self._part = part
        self._thought.append(text)
        events.append(self._block_delta({"type": "thinking_delta", "thinking": text}))
        return events

    def _added(self, item: dict[str, Any]) -> list[Event]:
        """Open a tool_use block as soon as the call begins, so its arguments reach the client while they grow."""
        if item.get("type") != "function_call" or not item.get("id"):
            return []
        return self._start_call(item)

    def _start_call(self, item: dict[str, Any]) -> list[Event]:
        events = self._close()
        name = item.get("name") or ""
        self._call = (item.get("id"), [])
        events.append(self._open({"type": "tool_use", "id": item.get("call_id") or item.get("id"),
                                  "name": self.names.get(name, name), "input": {}}))
        return events

    def _argument(self, item_id: str | None, text: str) -> list[Event]:
        return self._send_argument(text) if self._call and self._call[0] == item_id else []

    def _send_argument(self, text: str) -> list[Event]:
        if not text:
            return []
        self._call[1].append(text)
        return [self._block_delta({"type": "input_json_delta", "partial_json": text})]

    def _close_call(self, arguments: str | None = None) -> list[Event]:
        """Close the open tool call. Without `arguments` (a cut answer) the parts received so far count."""
        if self._call is None:
            return []
        raw = arguments or "".join(self._call[1]) or "{}"
        self._call = None
        try:
            value = json.loads(raw)
        except ValueError:
            value = {"_raw": raw}
        self.message["content"][-1]["input"] = value
        return [self._stop()]

    def _close(self) -> list[Event]:
        """Close whichever block is open."""
        return self._close_thought() + self._close_text() + self._close_call()

    def _close_thought(self) -> list[Event]:
        if self._thought is None:
            return []
        self.message["content"][-1].update(thinking="".join(self._thought), signature=SUMMARY_SIGNATURE)
        self._thought = None
        return [self._block_delta({"type": "signature_delta", "signature": SUMMARY_SIGNATURE}), self._stop()]

    def _index(self) -> int:
        return len(self.message["content"]) - 1

    def _open(self, block: dict[str, Any]) -> Event:
        self.message["content"].append(block)
        return ("content_block_start", {"type": "content_block_start", "index": self._index(),
                                        "content_block": dict(block)})

    def _block_delta(self, delta: dict[str, Any]) -> Event:
        return ("content_block_delta", {"type": "content_block_delta", "index": self._index(), "delta": delta})

    def _stop(self) -> Event:
        return ("content_block_stop", {"type": "content_block_stop", "index": self._index()})

    def _close_text(self) -> list[Event]:
        if self._text is None:
            return []
        self.message["content"][-1]["text"] = "".join(self._text)
        self._text = None
        return [self._stop()]

    def _finish(self, response: dict[str, Any], incomplete: bool) -> list[Event]:
        events = self._close()
        reason =(response.get("incomplete_details") or {}).get("reason")
        if incomplete and reason != "interrupted":
            stop = "refusal" if reason == "content_filter" else "max_tokens"
        else:
            stop = "tool_use" if any(b["type"] == "tool_use" for b in self.message["content"]) else "end_turn"
        used = response.get("usage") or {}
        cached = (used.get("input_tokens_details") or {}).get("cached_tokens") or 0
        usage = {"input_tokens": max((used.get("input_tokens") or 0) - cached, 0),
                 "output_tokens": used.get("output_tokens") or 0,
                 "cache_read_input_tokens": cached, "cache_creation_input_tokens": 0}
        self.message.update(stop_reason=stop, usage=usage)
        self.done = True
        delta = {"stop_reason": stop, "stop_sequence": None}
        return events + [("message_delta", {"type": "message_delta", "delta": delta, "usage": usage}),
                         ("message_stop", {"type": "message_stop"})]
