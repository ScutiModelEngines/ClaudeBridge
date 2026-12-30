"""Map Claude Code stream-json objects to browser events."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from src.ui.media_files import MEDIA_TYPES
from src.ui.speed import SpeedMeter

# Some models put a placeholder such as <value#851b90a7> in front of a task title; it means nothing to the reader.
_PLACEHOLDER = re.compile(r"<value#[0-9a-f]{4,}>\s*")
_TASK_CREATED = re.compile(r"^Task #(\d+) created(?: successfully)?(?::|$)")
_MEDIA_TOOLS = frozenset({
    "mcp__claudebridge-image__generate_image",
    "mcp__claudebridge-tts__speak",
    "mcp__claudebridge-video__generate_video",
})
_MEDIA_LINE = re.compile(r"^Saved:[ \t]*([^\r\n]+)", re.MULTILINE)


@dataclass
class MapState:
    message_id: str = ""
    blocks: dict[int, tuple[dict, list[str]]] = field(default_factory=dict)
    tool_names: dict[str, str] = field(default_factory=dict)
    last_total_cost: float = 0.0
    model_counts: dict[str, dict] = field(default_factory=dict)
    last_total_tokens: int | None = None  # None: resumed on another computer, from an unknown total
    last_total_output: int = 0  # known whenever last_total_tokens is
    turn_started_at: float | None = None
    now: float = 0.0
    tasks: dict[str, dict] = field(default_factory=dict)
    task_calls: dict[str, tuple[str, dict]] = field(default_factory=dict)
    todo_shown: bool = False  # the reader currently sees a non-empty checklist
    background_tasks: int = 0
    model: str = ""  # the model that answered the turn, from its assistant messages
    speed: SpeedMeter = field(default_factory=SpeedMeter)

    def reset_tasks(self) -> dict | None:
        """Start a new request with an empty checklist; returns the event that clears a shown one."""
        self.tasks.clear()
        self.task_calls.clear()
        if not self.todo_shown:
            return None
        self.todo_shown = False
        return {"type": "todos", "items": []}


def model_deltas(result: dict, state: MapState) -> list[dict]:
    rows = []
    tracking = bool(state.model_counts)
    for model, values in (result.get("modelUsage") or {}).items():
        previous = state.model_counts.get(model, {})
        current = {key: values[key] for key in ("inputTokens", "outputTokens", "cacheReadInputTokens",
                                                "cacheCreationInputTokens") if isinstance(values.get(key), int)}
        state.model_counts[model] = current
        if not tracking and state.last_total_tokens not in (0, None):
            continue
        if state.last_total_tokens is None or any(v < previous.get(k, 0) for k, v in current.items()):
            continue
        delta = {k: v - previous.get(k, 0) for k, v in current.items()}
        if any(delta.values()):
            rows.append({"model": model, **delta})
    return rows


def total_tokens(result: dict) -> int:
    """Every token of the conversation so far, subagents included; `usage` of a result has the main turn only."""
    return total_output(result) + sum(used.get(key) or 0 for used in (result.get("modelUsage") or {}).values()
                                      for key in ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"))


def total_output(result: dict) -> int:
    return sum(used.get("outputTokens") or 0 for used in (result.get("modelUsage") or {}).values())


def usage_tokens(usage: dict) -> int:
    return sum(usage.get(key) or 0 for key in
               ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))


def _media_file_name(content: object) -> str | None:
    """Extract a media basename from a Saved line in a string or MCP text block."""
    if isinstance(content, str):
        texts = [content]
    elif isinstance(content, list):
        texts = [block["text"] for block in content if isinstance(block, dict)
                 and block.get("type") == "text" and isinstance(block.get("text"), str)]
    else:
        return None
    for text in texts:
        for match in _MEDIA_LINE.finditer(text):
            name = re.split(r"[/\\]", match[1].strip().strip('"'))[-1]
            suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            if suffix in MEDIA_TYPES:
                return name
    return None


def _media_event(tool_use_id: str, content: object, state: MapState) -> dict | None:
    """A media event for one of the three media tools when its result names a media file;
    None when there is nothing to show."""
    name = state.tool_names.get(tool_use_id)
    if name not in _MEDIA_TOOLS:
        return None
    file_name = _media_file_name(content)
    if file_name is None:
        return None
    return {"type": "media", "tool_use_id": tool_use_id, "name": name, "file": file_name}


def tool_result_events(blocks: object, state: MapState, output: object) -> list[dict]:
    events: list[dict] = []
    if not isinstance(blocks, list):
        return events
    for block in blocks:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        tool_use_id = block.get("tool_use_id")
        if not isinstance(tool_use_id, str):
            continue
        content = block.get("content", "")
        is_error = block.get("is_error", False)
        events.append({"type": "tool_result", "tool_use_id": tool_use_id,
                       "content": content, "is_error": is_error})
        task_call = state.task_calls.pop(tool_use_id, None)
        if not is_error:
            if task_call is not None:
                update = _task_result(*task_call, content, output if isinstance(output, dict) else {}, state)
                if update is not None:
                    events.append(update)
            media = _media_event(tool_use_id, content, state)
            if media is not None:
                events.append(media)
    return events


def _clean(text) -> str:
    return _PLACEHOLDER.sub("", str(text)).strip()


def tool_use_events(block: dict, state: MapState) -> list[dict]:
    tool_id, name = block["id"], block["name"]
    if tool_id in state.tool_names:
        return []
    state.tool_names[tool_id] = name
    tool_input = block.get("input") or {}
    events = [{"type": "tool_use", "tool_use_id": tool_id, "name": name, "input": tool_input}]
    if name == "TodoWrite":
        items = [{"content": _clean(todo["content"]), "status": todo["status"]}
                 for todo in tool_input.get("todos", [])]
        state.todo_shown = bool(items)
        events.append({"type": "todos", "items": items})
    elif name in ("TaskCreate", "TaskUpdate"):
        state.task_calls[tool_id] = (name, tool_input)
    return events


def _task_result(name: str, tool_input: dict, content: object, output: dict, state: MapState) -> dict | None:
    """Apply confirmed task changes using Claude Code's assigned IDs."""
    if name == "TaskCreate":
        created = output.get("task")
        task_id = created.get("id") if isinstance(created, dict) else None
        if not task_id:  # Older transcripts can have only the rendered tool result.
            match = _TASK_CREATED.match(content) if isinstance(content, str) else None
            if match is None:
                return None
            task_id = match[1]
        subject = created.get("subject") if isinstance(created, dict) else None
        state.tasks[str(task_id)] = {"content": _clean(subject or tool_input.get("subject") or ""), "status": "pending"}
    else:
        task_id = str(tool_input.get("taskId"))
        if output.get("success") is False or task_id not in state.tasks:
            return None
        status = tool_input.get("status")
        if status == "deleted":
            del state.tasks[task_id]
        else:
            task = state.tasks[task_id]
            if isinstance(status, str):
                task["status"] = status
            if tool_input.get("subject"):
                task["content"] = _clean(tool_input["subject"])
    return _todos(state)


def _todos(state: MapState) -> dict:
    items = [task.copy() for task in state.tasks.values()]
    state.todo_shown = bool(items)
    return {"type": "todos", "items": items}


def _stream_event(event: dict, state: MapState) -> list[dict]:
    kind = event.get("type")
    if kind == "message_start":
        state.message_id = event["message"]["id"]
        state.blocks.clear()
        speed = state.speed.start(event["message"].get("model"), state.turn_started_at)
        state.speed.prompt(event["message"].get("usage"))
        return [speed] if speed else []
    elif kind == "message_delta":
        state.speed.usage(event.get("usage"))
    elif kind == "message_stop":
        speed = state.speed.stop(state.now)
        return [speed] if speed else []
    elif kind == "content_block_start":
        index, block = event["index"], event["content_block"]
        state.speed.begin(state.now)
        if block["type"] == "tool_use":
            state.blocks[index] = (block, [])
    elif kind == "content_block_delta":
        index, delta = event["index"], event["delta"]
        delta_type = delta.get("type")
        key = {"text_delta": "text", "thinking_delta": "thinking", "input_json_delta": "partial_json"}.get(delta_type)
        speed = state.speed.delta(state.now, len(delta[key]) if key else 0)
        speeds = [speed] if speed else []
        if delta_type in ("text_delta", "thinking_delta"):
            return [{"type": delta_type, "message_id": state.message_id,
                     "block": index, "text": delta[key]}, *speeds]
        if delta_type == "input_json_delta" and index in state.blocks:
            state.blocks[index][1].append(delta["partial_json"])
        return speeds
    elif kind == "content_block_stop":
        pending = state.blocks.pop(event["index"], None)
        if pending is not None:
            block, parts = pending
            if parts:
                try:
                    tool_input = json.loads("".join(parts))
                except ValueError:
                    return []  # The whole assistant message can still supply the completed input.
                if not isinstance(tool_input, dict):
                    return []
                block = {**block, "input": tool_input}
            return tool_use_events(block, state)
    return []


def map_line(obj: dict, state: MapState) -> list[dict]:
    """Map one line using the runner-supplied timestamp in state.now."""
    kind = obj.get("type")
    if kind == "stream_event":
        return _stream_event(obj.get("event") or {}, state)
    if kind == "system" and obj.get("subtype") == "init":
        return [{"type": "session", "claude_session_id": obj["session_id"],
                 "cwd": obj.get("cwd"), "model": obj.get("model")}]
    if kind == "system" and obj.get("subtype") == "background_tasks_changed":
        tasks = obj.get("tasks")
        if not isinstance(tasks, list):
            return []
        count = sum(isinstance(task, dict) and not task.get("ambient") for task in tasks)
        if count == state.background_tasks:
            return []
        state.background_tasks = count
        return [{"type": "background", "count": count}]
    if kind == "assistant":
        message = obj["message"]
        if message.get("model") and message["model"] != "<synthetic>":
            state.model = message["model"]
        blocks = [block for block in message["content"]
                  if block["type"] in ("text", "thinking", "tool_use")]
        events = [{"type": "message", "message_id": message["id"],
                   "role": message.get("role", "assistant"), "blocks": blocks}]
        for block in blocks:
            if block["type"] == "tool_use":
                events.extend(tool_use_events(block, state))
        return events
    if kind == "user":
        if not obj.get("parent_tool_use_id"):
            state.speed.asked_at = state.now
        content = obj["message"].get("content")
        if isinstance(content, list):
            return tool_result_events(content, state, obj.get("tool_use_result", obj.get("toolUseResult")))
    request = obj.get("request") or {}
    if kind == "control_request" and request.get("subtype") == "can_use_tool":
        name = request["tool_name"]
        tool_id = request.get("tool_use_id") or next(
            (tool_id for tool_id in reversed(state.tool_names) if state.tool_names[tool_id] == name), None
        )
        return [{"type": "permission_request", "request_id": obj["request_id"],
                 "tool_use_id": tool_id, "name": name, "input": request.get("input") or {},
                 "description": request.get("description"), "suggestions": request.get("permission_suggestions") or []}]
    if kind == "result":
        total = float(obj.get("total_cost_usd") or 0)
        elapsed = state.now - state.turn_started_at if state.turn_started_at is not None else 0.0
        duration_ms = obj.get("duration_ms")
        usage = obj.get("usage") or {}
        tokens, known = total_tokens(obj), state.last_total_tokens
        output = total_output(obj)
        events = [{"type": "usage", "cost_usd": total,
                   "model_deltas": model_deltas(obj, state),
                   "cache_writes": usage.get("cache_creation_input_tokens"),
                   "reported_cost": isinstance(obj.get("total_cost_usd"), (int, float)) and total >= state.last_total_cost,
                   "last_cost_usd": max(0.0, round(total - state.last_total_cost, 12)),
                   "duration_s": duration_ms / 1000 if duration_ms is not None else max(0.0, elapsed),
                   "input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0),
                   "cached_tokens": usage.get("cache_read_input_tokens", 0),
                   "tokens": max(usage_tokens(usage), 0 if known is None else tokens - known),
                   "tokens_output": max(usage.get("output_tokens") or 0, 0 if known is None else output - state.last_total_output),
                   "started_at": state.turn_started_at, "finished_at": state.now, "model": state.model,
                   "speeds": state.speed.finish()},
                  {"type": "status", "state": "idle"}]
        state.last_total_cost = total
        state.last_total_tokens = max(known or 0, tokens)
        state.last_total_output = max(state.last_total_output, output)
        state.turn_started_at = None
        state.blocks.clear()
        state.tool_names.clear()
        state.task_calls.clear()
        state.message_id = ""
        state.model = ""
        return events
    return []
