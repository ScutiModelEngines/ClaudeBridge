"""Pure translation between Anthropic Messages and OpenAI Chat Completions for FreeModels."""
from __future__ import annotations

import json
import uuid
from typing import Any, Callable, Mapping

from src.errors import BridgeError, upstream_error

FINISH_REASONS = {"stop": "end_turn", "length": "max_tokens", "tool_calls": "tool_use",
                  "function_call": "tool_use", "content_filter": "refusal"}
MALFORMED_CHUNK = "The model stream sent a malformed chunk."
INVALID_ARGUMENTS = "The model stream returned invalid tool arguments."


def trailing_tool_results(body: dict) -> tuple[str, ...]:
    """Return the tool-use ids answered by the trailing user message only."""
    if not isinstance(body, dict):
        return ()
    messages = body.get("messages")
    if not isinstance(messages, list) or not messages:
        return ()
    message = messages[-1]
    if not isinstance(message, dict) or message.get("role") != "user":
        return ()
    content = message.get("content")
    if not isinstance(content, list):
        return ()
    ids: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") != "tool_result":
            continue
        value = block.get("tool_use_id")
        if not isinstance(value, str) or not value:
            raise BridgeError(400, "Malformed request body.")
        ids.append(value)
    return tuple(ids)


def to_chat(body: dict, *, model_id: str, upstream_tool_ids: Mapping[str, str]) -> dict[str, Any]:
    """Return an OpenAI Chat Completions request for an Anthropic Messages request."""
    try:
        return _to_chat(body, model_id, upstream_tool_ids)
    except BridgeError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise BridgeError(400, "Malformed request body.") from error


def _to_chat(body: dict, model_id: str, upstream_tool_ids: Mapping[str, str]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise TypeError
    if not isinstance(model_id, str) or not model_id:
        raise BridgeError(400, "Malformed request body.")
    tools, tool_names = _tools(body.get("tools"))
    choice, parallel = _tool_choice(body.get("tool_choice"), tool_names, bool(tools))
    messages: list[dict[str, Any]] = []
    system = _system_text(body.get("system"))
    if system:
        messages.append({"role": "system", "content": system})
    messages += _messages(body["messages"], upstream_tool_ids)
    payload: dict[str, Any] = {"model": model_id, "messages": messages, "stream": True,
                               "stream_options": {"include_usage": True}}
    if body.get("max_tokens") is not None:
        payload["max_tokens"] = body["max_tokens"]
    for key in ("temperature", "top_p"):
        if body.get(key) is not None:
            payload[key] = body[key]
    if body.get("stop_sequences"):
        payload["stop"] = body["stop_sequences"]
    if tools:
        payload["tools"] = tools
        payload["parallel_tool_calls"] = parallel
        if choice is not None:
            payload["tool_choice"] = choice
    return payload


def _system_text(system: Any) -> str:
    if system is None:
        return ""
    if isinstance(system, str):
        return system
    if not isinstance(system, list):
        raise TypeError
    parts: list[str] = []
    for block in system:
        if not isinstance(block, dict):
            raise TypeError
        if block["type"] != "text":
            raise BridgeError(400, f"Unsupported content block type: {block['type']!r}.")
        if not isinstance(block["text"], str):
            raise TypeError
        parts.append(block["text"])
    return "\n\n".join(parts)


def _tools(value: Any) -> tuple[list[dict[str, Any]], set[str]]:
    if value is None:
        return [], set()
    if not isinstance(value, list):
        raise TypeError
    tools: list[dict[str, Any]] = []
    names: set[str] = set()
    for tool in value:
        if not isinstance(tool, dict):
            raise TypeError
        if "input_schema" not in tool:
            label = tool.get("type") or tool.get("name") or "unknown"
            raise BridgeError(400, f"Unsupported tool type: {label}.")
        name = tool["name"]
        schema = tool["input_schema"]
        description = tool.get("description") or ""
        if not isinstance(name, str) or not isinstance(description, str) or not isinstance(schema, dict):
            raise TypeError
        names.add(name)
        tools.append({"type": "function", "function": {"name": name, "description": description,
                                                      "parameters": schema}})
    return tools, names


def _tool_choice(value: Any, tool_names: set[str], has_tools: bool) -> tuple[Any, bool]:
    if value is None:
        return None, True
    if not isinstance(value, dict):
        raise TypeError
    if not has_tools:
        raise BridgeError(400, "tool_choice requires tools.")
    kind = value["type"]
    disable_parallel = value.get("disable_parallel_tool_use", False)
    if not isinstance(disable_parallel, bool):
        raise TypeError
    if kind == "auto":
        choice: Any = "auto"
    elif kind == "any":
        choice = "required"
    elif kind == "none":
        choice = "none"
    elif kind == "tool":
        name = value["name"]
        if not isinstance(name, str) or name not in tool_names:
            raise BridgeError(400, f"Tool choice names an unknown tool: {name!r}.")
        choice = {"type": "function", "function": {"name": name}}
    else:
        raise BridgeError(400, f"Unsupported tool choice type: {kind!r}.")
    return choice, not disable_parallel


def _messages(messages: Any, upstream_tool_ids: Mapping[str, str]) -> list[dict[str, Any]]:
    if not isinstance(messages, list):
        raise TypeError
    out: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict):
            raise TypeError
        role = message["role"]
        content = message["content"]
        if role == "assistant":
            out.append(_assistant(content, upstream_tool_ids))
        elif role == "user":
            out += _user(content, upstream_tool_ids)
        elif role == "system":
            out.append({"role": "system", "content": _role_text(content)})
        else:
            raise BridgeError(400, f"Unsupported message role: {role!r}.")
    return out


def _role_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        raise TypeError
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            raise TypeError
        if block["type"] != "text":
            raise BridgeError(400, f"Unsupported content block type: {block['type']!r}.")
        text = block["text"]
        if not isinstance(text, str):
            raise TypeError
        parts.append(text)
    return "\n\n".join(parts)


def _upstream_id(public_id: Any, mapping: Mapping[str, str]) -> str:
    if not isinstance(public_id, str) or not public_id:
        raise BridgeError(400, "Malformed request body.")
    value = mapping.get(public_id)
    if isinstance(value, str) and value:
        return value
    raise BridgeError(400, "Unresolved tool id.")


def _user(content: Any, upstream_tool_ids: Mapping[str, str]) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"role": "user", "content": content}]
    if not isinstance(content, list):
        raise TypeError
    out: list[dict[str, Any]] = []
    pending: list[str] = []

    def flush() -> None:
        if pending:
            out.append({"role": "user", "content": "\n".join(pending)})
            pending.clear()

    for block in content:
        if not isinstance(block, dict):
            raise TypeError
        kind = block["type"]
        if kind == "text":
            text = block["text"]
            if not isinstance(text, str):
                raise TypeError
            pending.append(text)
        elif kind == "tool_result":
            flush()
            out.append(_tool_result(block, upstream_tool_ids))
        else:
            raise BridgeError(400, f"Unsupported content block type: {kind!r}.")
    flush()
    return out


def _tool_result(block: dict[str, Any], upstream_tool_ids: Mapping[str, str]) -> dict[str, Any]:
    tool_call_id = _upstream_id(block["tool_use_id"], upstream_tool_ids)
    content = block.get("content")
    if content is None:
        text = ""
    elif isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts: list[str] = []
        for inner in content:
            if not isinstance(inner, dict):
                raise TypeError
            if inner["type"] != "text":
                raise BridgeError(400, f"Unsupported content block type: {inner['type']!r}.")
            value = inner["text"]
            if not isinstance(value, str):
                raise TypeError
            parts.append(value)
        text = "\n".join(parts)
    else:
        raise TypeError
    if block.get("is_error"):
        text = f"Error: {text}"
    return {"role": "tool", "tool_call_id": tool_call_id, "content": text}


def _assistant(content: Any, upstream_tool_ids: Mapping[str, str]) -> dict[str, Any]:
    if isinstance(content, str):
        return {"role": "assistant", "content": content}
    if not isinstance(content, list):
        raise TypeError
    texts: list[str] = []
    calls: list[dict[str, Any]] = []
    for block in content:
        if not isinstance(block, dict):
            raise TypeError
        kind = block["type"]
        if kind == "text":
            text = block["text"]
            if not isinstance(text, str):
                raise TypeError
            texts.append(text)
        elif kind == "tool_use":
            call_id = _upstream_id(block["id"], upstream_tool_ids)
            name = block["name"]
            if not isinstance(name, str) or not name:
                raise TypeError
            calls.append({"id": call_id, "type": "function",
                          "function": {"name": name, "arguments": json.dumps(block["input"])}})
        else:
            raise BridgeError(400, f"Unsupported content block type: {kind!r}.")
    text = "\n".join(texts)
    if calls:
        return {"role": "assistant", "content": text or None, "tool_calls": calls}
    return {"role": "assistant", "content": text}


class _ToolCall:
    __slots__ = ("index", "upstream_id", "public_id", "name", "arguments", "block_index", "started_seq", "closed")

    def __init__(self, index: int) -> None:
        self.index = index
        self.upstream_id: str | None = None
        self.public_id: str | None = None
        self.name = ""
        self.arguments: list[str] = []
        self.block_index: int | None = None
        self.started_seq = -1
        self.closed = False


class ChatStream:
    """Decode OpenAI Chat Completions chunks into Anthropic stream events and a complete message."""

    def __init__(self, public_model: str, *, new_tool_id: Callable[[str], str]) -> None:
        self.public_model = public_model
        self._new_tool_id = new_tool_id
        self.done = False
        self.error: BridgeError | None = None
        self.message: dict[str, Any] = {
            "id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant", "model": public_model,
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }
        self._started = False
        self._seq = 0
        self._text: list[str] | None = None
        self._text_index: int | None = None
        self._calls: dict[int, _ToolCall] = {}
        self._active: list[_ToolCall] = []
        self._usage = (0, 0, 0)
        self._finish_reason: str | None = None

    def feed(self, chunk: dict) -> list[dict[str, Any]]:
        """Accept one decoded SSE JSON chunk and return the Anthropic events it produces."""
        if self.error is not None:
            raise self.error
        if self.done:
            return []
        seq = self._seq
        self._seq += 1
        events = self._start_events()
        try:
            events += self._feed(chunk, seq)
        except BridgeError as error:
            self.error, self.done = error, True
            raise
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            bridge = BridgeError(502, MALFORMED_CHUNK)
            self.error, self.done = bridge, True
            raise bridge from error
        return events

    def finish(self) -> list[dict[str, Any]]:
        """Finish the message after the upstream [DONE] marker."""
        if self.error is not None:
            raise self.error
        if self.done:
            return []
        events = self._start_events()
        try:
            if self._finish_reason is None:
                raise BridgeError(502, "The model stream ended without a finish reason.")
            events += self._close_text()
            for call in list(self._active):
                events += self._close_call(call)
            for call in self._calls.values():
                if call.block_index is None or not call.closed:
                    raise BridgeError(502, "The model stream sent an incomplete tool call.")
            has_tool = any(block["type"] == "tool_use" for block in self.message["content"])
            stop = FINISH_REASONS[self._finish_reason]
            if stop == "tool_use" and not has_tool:
                raise BridgeError(502, "The model stream finished without a tool call.")
            if stop == "end_turn" and has_tool:
                stop = "tool_use"
            prompt, completion, cached = self._usage
            usage = {"input_tokens": max(prompt - cached, 0), "output_tokens": completion,
                     "cache_read_input_tokens": cached, "cache_creation_input_tokens": 0}
            self.message.update(stop_reason=stop, usage=usage)
            self.done = True
            return events + [
                {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage},
                {"type": "message_stop"},
            ]
        except BridgeError as error:
            self.error, self.done = error, True
            raise
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            bridge = BridgeError(502, "The model stream sent an incomplete tool call.")
            self.error, self.done = bridge, True
            raise bridge from error

    def result(self) -> dict[str, Any]:
        """Return the complete Anthropic message of a finished stream."""
        if self.error is not None:
            raise self.error
        if not self.done:
            error = BridgeError(502, "The model stream ended early.")
            self.error, self.done = error, True
            raise error
        return self.message

    def _start_events(self) -> list[dict[str, Any]]:
        if self._started:
            return []
        self._started = True
        return [{"type": "message_start", "message": {**self.message, "content": []}}]

    def _feed(self, chunk: Any, seq: int) -> list[dict[str, Any]]:
        if not isinstance(chunk, dict):
            raise BridgeError(502, MALFORMED_CHUNK)
        if chunk.get("error") is not None:
            detail = chunk["error"]
            code = ""
            resets_at = None
            if isinstance(detail, dict):
                value = detail.get("code") or detail.get("type")
                if isinstance(value, str):
                    code = value
                resets_at = detail.get("resets_at")
            raise upstream_error(502, code, "The model service failed.", resets_at=resets_at)
        choices = chunk.get("choices")
        usage = chunk.get("usage")
        if choices is None and usage is None:
            raise BridgeError(502, MALFORMED_CHUNK)
        if choices is None:
            choices = []
        if not isinstance(choices, list):
            raise BridgeError(502, MALFORMED_CHUNK)
        if usage is not None:
            if not isinstance(usage, dict):
                raise BridgeError(502, "The model stream sent malformed usage.")
            self._record_usage(usage)
        if not choices:
            return []
        if len(choices) != 1:
            raise BridgeError(502, "The model stream returned more than one choice.")
        choice = choices[0]
        if not isinstance(choice, dict):
            raise BridgeError(502, MALFORMED_CHUNK)
        index = choice.get("index")
        if index is not None and (not isinstance(index, int) or isinstance(index, bool) or index != 0):
            raise BridgeError(502, MALFORMED_CHUNK)
        delta = choice.get("delta")
        finish_reason = choice.get("finish_reason")
        if delta is None:
            if finish_reason is None:
                raise BridgeError(502, MALFORMED_CHUNK)
            delta = {}
        if not isinstance(delta, dict):
            raise BridgeError(502, MALFORMED_CHUNK)
        if finish_reason is not None:
            if not isinstance(finish_reason, str) or finish_reason not in FINISH_REASONS:
                raise BridgeError(502, "The model stream stopped with an unknown reason.")
            if self._finish_reason is not None and self._finish_reason != finish_reason:
                raise BridgeError(502, "The model stream sent conflicting finish reasons.")
        if self._finish_reason is not None and (delta.get("content") or delta.get("tool_calls")):
            raise BridgeError(502, "The model stream sent content after finishing.")
        events = self._delta(delta, seq)
        if finish_reason is not None:
            self._finish_reason = finish_reason
        return events

    def _record_usage(self, usage: dict[str, Any]) -> None:
        def count(value: Any) -> int:
            if value is None:
                return 0
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise BridgeError(502, "The model stream sent malformed usage.")
            return value

        prompt = count(usage.get("prompt_tokens"))
        completion = count(usage.get("completion_tokens"))
        details = usage.get("prompt_tokens_details")
        if details is None:
            cached = 0
        elif isinstance(details, dict):
            cached = count(details.get("cached_tokens"))
        else:
            raise BridgeError(502, "The model stream sent malformed usage.")
        self._usage = (prompt, completion, cached)

    def _delta(self, delta: dict[str, Any], seq: int) -> list[dict[str, Any]]:
        role = delta.get("role")
        if role is not None and role != "assistant":
            raise BridgeError(502, "Unsupported message role in stream.")
        events: list[dict[str, Any]] = []
        content = delta.get("content")
        if content is not None:
            if not isinstance(content, str):
                raise BridgeError(502, "The model stream sent malformed text.")
            events += self._text_delta(content)
        tool_calls = delta.get("tool_calls")
        if tool_calls is not None:
            if not isinstance(tool_calls, list):
                raise BridgeError(502, "The model stream sent malformed tool calls.")
            indices = {item["index"] for item in tool_calls
                       if isinstance(item, dict) and isinstance(item.get("index"), int)
                       and not isinstance(item.get("index"), bool)}
            for item in tool_calls:
                events += self._tool_delta(item, seq, indices)
        return events

    def _text_delta(self, text: str) -> list[dict[str, Any]]:
        if not text:
            return []
        events: list[dict[str, Any]] = []
        if self._text is None:
            events += self._close_active()
            block_index = len(self.message["content"])
            self.message["content"].append({"type": "text", "text": ""})
            self._text = []
            self._text_index = block_index
            events.append({"type": "content_block_start", "index": block_index,
                           "content_block": {"type": "text", "text": ""}})
        self._text.append(text)
        events.append({"type": "content_block_delta", "index": self._text_index,
                       "delta": {"type": "text_delta", "text": text}})
        return events

    def _close_text(self) -> list[dict[str, Any]]:
        if self._text is None:
            return []
        index = self._text_index
        self.message["content"][index]["text"] = "".join(self._text)
        self._text = None
        self._text_index = None
        return [{"type": "content_block_stop", "index": index}]

    def _close_active(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for call in list(self._active):
            events += self._close_call(call)
        return events

    def _close_call(self, call: _ToolCall) -> list[dict[str, Any]]:
        if call.closed:
            return []
        if call.block_index is None or call.public_id is None or not call.name:
            raise BridgeError(502, "The model stream sent an incomplete tool call.")
        raw = "".join(call.arguments)
        if not raw.strip():
            value: dict[str, Any] = {}
        else:
            try:
                parsed = json.loads(raw)
            except ValueError as error:
                raise BridgeError(502, INVALID_ARGUMENTS) from error
            if not isinstance(parsed, dict):
                raise BridgeError(502, INVALID_ARGUMENTS)
            value = parsed
        self.message["content"][call.block_index]["input"] = value
        call.closed = True
        if call in self._active:
            self._active.remove(call)
        return [{"type": "content_block_stop", "index": call.block_index}]

    def _tool_delta(self, item: Any, seq: int, chunk_indices: set[int]) -> list[dict[str, Any]]:
        if not isinstance(item, dict):
            raise BridgeError(502, "The model stream sent malformed tool calls.")
        index = item.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            raise BridgeError(502, "The model stream sent a tool call without a valid index.")
        call = self._calls.get(index)
        if call is None:
            call = _ToolCall(index)
            self._calls[index] = call
        if call.closed:
            raise BridgeError(502, "The model stream sent a tool call delta after it ended.")
        events: list[dict[str, Any]] = []
        upstream_id = item.get("id")
        if upstream_id is not None:
            if not isinstance(upstream_id, str) or not upstream_id:
                raise BridgeError(502, "The model stream sent a malformed tool call id.")
            if call.upstream_id is None:
                call.upstream_id = upstream_id
            elif call.upstream_id != upstream_id:
                raise BridgeError(502, "The model stream changed a tool call id.")
        kind = item.get("type")
        if kind is not None and kind != "function":
            raise BridgeError(502, "Unsupported tool call type in stream.")
        function = item.get("function")
        if function is not None:
            if not isinstance(function, dict):
                raise BridgeError(502, "The model stream sent malformed tool calls.")
            name = function.get("name")
            if name is not None:
                if not isinstance(name, str):
                    raise BridgeError(502, "The model stream sent a malformed tool name.")
                if name:
                    if not call.name:
                        call.name = name
                    elif call.name != name:
                        raise BridgeError(502, "The model stream changed a tool name.")
            arguments = function.get("arguments")
            if arguments is not None:
                if not isinstance(arguments, str):
                    raise BridgeError(502, "The model stream sent malformed tool arguments.")
                if arguments:
                    call.arguments.append(arguments)
                    if call.block_index is not None:
                        events.append({"type": "content_block_delta", "index": call.block_index,
                                       "delta": {"type": "input_json_delta", "partial_json": arguments}})
        if call.block_index is None and call.upstream_id is not None and call.name:
            events += self._start_call(call, seq, chunk_indices)
        return events

    def _start_call(self, call: _ToolCall, seq: int, chunk_indices: set[int]) -> list[dict[str, Any]]:
        events = self._close_text()
        for active in list(self._active):
            if active.started_seq < seq and active.index not in chunk_indices:
                events += self._close_call(active)
        public_id = self._new_tool_id(call.upstream_id or "")
        if not isinstance(public_id, str) or not public_id:
            raise BridgeError(502, "The bridge could not assign a tool call id.")
        call.public_id = public_id
        block_index = len(self.message["content"])
        call.block_index = block_index
        call.started_seq = seq
        self.message["content"].append({"type": "tool_use", "id": public_id, "name": call.name, "input": {}})
        self._active.append(call)
        events.append({"type": "content_block_start", "index": block_index,
                       "content_block": {"type": "tool_use", "id": public_id, "name": call.name, "input": {}}})
        buffered = "".join(call.arguments)
        if buffered:
            events.append({"type": "content_block_delta", "index": block_index,
                           "delta": {"type": "input_json_delta", "partial_json": buffered}})
        return events
