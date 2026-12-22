"""Map Claude Code stream-json objects to browser events."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from src.ui.speed import SpeedMeter


# Some models put a placeholder such as <value#851b90a7> in front of a task title; it means nothing to the reader.
_PLACEHOLDER = re.compile(r"<value#[0-9a-f]{4,}>\s*")
_TASK_CREATED = re.compile(r"^Task #(\d+) created(?: successfully)?(?::|$)")

_MEDIA_TOOLS = frozenset({
    "mcp__claudebridge-image__generate_image",
    "mcp__claudebridge-tts__speak",
    "mcp__claudebridge-video__generate_video",
})
_MEDIA_SUFFIXES = {"png", "jpg", "jpeg", "webp", "gif", "wav", "mp3", "ogg", "flac", "m4a", "aac", "mp4", "webm"}
_MEDIA_LINE = re.compile(r"^Saved:[ \t]*([^\r\n]+)", re.MULTILINE)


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
            if suffix in _MEDIA_SUFFIXES:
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


def _tool_results(blocks: object, state: MapState, output: object) -> list[dict]:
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


@dataclass
class MapState:
    message_id: str = ""
    blocks: dict[int, tuple[dict, list[str]]] = field(default_factory=dict)
    tool_names: dict[str, str] = field(default_factory=dict)
    last_total_cost: float = 0.0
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


def _tool_use(block: dict, state: MapState) -> list[dict]:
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
            return _tool_use(block, state)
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
                events.extend(_tool_use(block, state))
        return events
    if kind == "user":
        if not obj.get("parent_tool_use_id"):
            state.speed.asked_at = state.now
        content = obj["message"].get("content")
        if isinstance(content, list):
            return _tool_results(content, state, obj.get("tool_use_result", obj.get("toolUseResult")))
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
        events = [{"type": "usage", "cost_usd": total,
                   "last_cost_usd": max(0.0, round(total - state.last_total_cost, 12)),
                   "duration_s": duration_ms / 1000 if duration_ms is not None else max(0.0, elapsed),
                   "input_tokens": usage.get("input_tokens", 0), "output_tokens": usage.get("output_tokens", 0),
                   "cached_tokens": usage.get("cache_read_input_tokens", 0),
                   "started_at": state.turn_started_at, "finished_at": state.now, "model": state.model,
                   "speeds": state.speed.finish()},
                  {"type": "status", "state": "idle"}]
        state.last_total_cost = total
        state.turn_started_at = None
        state.blocks.clear()
        state.tool_names.clear()
        state.task_calls.clear()
        state.message_id = ""
        state.model = ""
        return events
    return []


def _prompt_texts(row: dict) -> list[str]:
    """The typed text of a saved row; empty when the row is not a request of the user."""
    message = row.get("message")
    if row.get("type") != "user" or row.get("isSidechain") or row.get("isMeta") or not isinstance(message, dict):
        return []
    content = message.get("content")
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    return [str(block.get("text", "")) for block in content if isinstance(block, dict) and block.get("type") == "text"
            and str(block.get("text", "")).strip() and not str(block["text"]).lstrip().startswith("<")
            ] if isinstance(content, list) else []


def _queued_texts(row: dict) -> list[str]:
    """The text of a message Claude Code read in the middle of a turn, which it saves as an attachment."""
    attachment = row.get("attachment")
    if (row.get("type") != "attachment" or row.get("isSidechain") or not isinstance(attachment, dict)
            or attachment.get("type") != "queued_command" or attachment.get("commandMode") != "prompt"):
        return []
    prompt = attachment.get("prompt")
    if isinstance(prompt, str):
        return [prompt]
    return [str(block.get("text", "")) for block in prompt if isinstance(block, dict)
            and block.get("type") == "text"][:1] if isinstance(prompt, list) else []


def active_rows(rows: list[dict]) -> list[dict]:
    """The rows of the branch a conversation is on. A rewind keeps the file and continues from an earlier row, so a
    row whose parent lies before a later request drops everything after that parent."""
    kept: list[dict] = []
    at: dict[str, int] = {}
    for row in rows:
        position = at.get(row.get("parentUuid")) if not row.get("isSidechain") else None
        if (position is not None and position < len(kept) and kept[position].get("uuid") == row["parentUuid"]
                and any(_prompt_texts(later) for later in kept[position + 1:])):
            del kept[position + 1:]
        if isinstance(row.get("uuid"), str):
            at[row["uuid"]] = len(kept)
        kept.append(row)
    return kept


_ATTACHED = re.compile(r"\n\n\[Attached: [^\n]*\]$")


def with_attachment_note(text: str, attached: list[str]) -> str:
    """Append the note that names a shown request's attachments."""
    if not attached:
        return text
    return text + ("\n\n" if text else "") + "[Attached: " + ", ".join(attached) + "]"


def typed_text(shown: str) -> str:
    """A shown request without the note that names its attachments."""
    return _ATTACHED.sub("", shown)


def _boundary(rows: list[dict]) -> int:
    """Position of the newest compact_boundary row, or -1."""
    return next((position for position in range(len(rows) - 1, -1, -1)
                 if rows[position].get("type") == "system" and rows[position].get("subtype") == "compact_boundary"), -1)


def rewind_point(rows: list[dict], shown: str, nth: int) -> tuple[list[dict], str | None, int]:
    """Content of the nth request from the end that reads `shown`, and the answer to resume at (None: the request
    opened the conversation) and the position of the request."""
    wanted = {shown, typed_text(shown)}
    boundary = _boundary(rows)
    for index in range(len(rows) - 1, -1, -1):
        steered = _queued_texts(rows[index])
        if not wanted.intersection(steered or _prompt_texts(rows[index])):
            continue
        nth -= 1
        if nth:
            continue
        if steered:
            raise ValueError("A message sent while Claude was working cannot be retried.")
        if index < boundary:
            raise ValueError("A request from before the last compaction cannot be retried.")
        content = rows[index]["message"]["content"]
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        floor = boundary if boundary >= 0 else -1
        for before in range(index - 1, floor, -1):
            row = rows[before]
            if row.get("type") == "assistant" and not row.get("isSidechain") and isinstance(row.get("uuid"), str):
                return content, row["uuid"], index
        if boundary >= 0:
            # First request after a compaction: resume from its summary (or boundary), never from a compacted answer.
            for row in rows[boundary + 1:index]:
                if row.get("isCompactSummary") and isinstance(row.get("uuid"), str):
                    return content, row["uuid"], index
            if isinstance(rows[boundary].get("uuid"), str):
                return content, rows[boundary]["uuid"], index
            raise ValueError("A request after a compacted section has no resume point.")
        return content, None, index
    raise ValueError("That request is not in the saved conversation.")


def history_events(rows: list[dict], state: MapState | None = None) -> list[dict]:
    """Browser events for the saved rows of a Claude Code conversation, oldest first, so a resumed session shows
    what was said before. Claude Code keeps one row per content block; rows of one assistant message are merged."""
    if state is None:
        state = MapState()
    events: list[dict] = []
    messages: dict[str, dict] = {}
    last_assistant: dict | None = None
    after_assistant = False  # the row before this one was an assistant row
    count = 0
    for row in rows:
        if not row.get("isCompactSummary") and _prompt_texts(row):
            cleared = state.reset_tasks()
            if cleared is not None:
                events.append(cleared)
        for text in _queued_texts(row):
            count += 1
            after_assistant = False
            events.append({"type": "message", "message_id": f"past-user-{count}", "role": "user",
                           "blocks": [{"type": "text", "text": text}], "steered": True})
        message = row.get("message")
        if not isinstance(message, dict) or row.get("isSidechain") or row.get("isMeta") or row.get("isCompactSummary"):
            continue
        content = message.get("content")
        if row.get("type") == "assistant" and isinstance(content, list):
            blocks = [block for block in content if isinstance(block, dict) and block.get("type") in ("text", "thinking", "tool_use")]
            # Some routers send no message id: then consecutive assistant rows are one message.
            if not isinstance(message.get("id"), str):
                message_id = last_assistant["message_id"] if after_assistant else f"past-assistant-{len(events)}"
            else:
                message_id = message["id"]
            known = messages.get(message_id)
            if known is not None:
                known["blocks"].extend(blocks)
            else:
                known = {"type": "message", "message_id": message_id, "role": "assistant", "blocks": list(blocks)}
                messages[message_id] = known
                events.append(known)
            if isinstance(row.get("ccbTurn"), dict):
                known["done"] = row["ccbTurn"]
            last_assistant = known
            after_assistant = True
            for block in blocks:
                if block["type"] == "tool_use":
                    events.extend(_tool_use(block, state))
        elif row.get("type") == "user":
            after_assistant = False
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            events.extend(_tool_results(content, state, row.get("toolUseResult", row.get("tool_use_result"))))
            text_parts = []
            attached = []
            attachments = []
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "image":
                    source = block.get("source")
                    media = str(source.get("media_type", "")) if isinstance(source, dict) else ""
                    ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}.get(media, "png")
                    name = "image." + ext
                    attached.append(name)
                    attachments.append({"type": "attachment", "name": name, "media_type": media or "image/png",
                                        "data": str(source.get("data", "")) if isinstance(source, dict) else ""})
                    continue
                if block.get("type") != "text":
                    continue
                raw = str(block.get("text", ""))
                file_attachment = re.match(r"^File ([^\n]+):\n```\n([\s\S]*)\n```$", raw)
                if file_attachment:
                    name, body = file_attachment.groups()
                    attached.append(name)
                    attachments.append({"type": "attachment", "name": name, "media_type": "text/plain", "text": body})
                elif raw.strip() and not raw.lstrip().startswith("<"):
                    text_parts.append(raw)
            if text_parts or attached:
                text = with_attachment_note("\n\n".join(text_parts), attached)
                count += 1
                events.append({"type": "message", "message_id": f"past-user-{count}", "role": "user",
                               "blocks": [{"type": "text", "text": text}, *attachments]})
    return events


_COUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[kKmM]?"
_PERCENT = r"\d+(?:\.\d+)?"
_TOTALS = re.compile(
    rf"^\s*(?:[-*] )?\*{{0,2}}Tokens:\*{{0,2}}\s*({_COUNT})\s*/\s*({_COUNT})\s*\(({_PERCENT})%\)\s*$",
    re.MULTILINE | re.IGNORECASE,
)


def _tokens(value: str) -> int:
    multiplier = {"k": 1000, "m": 1_000_000}.get(value[-1].lower())
    number = value[:-1] if multiplier else value
    return int(Decimal(number.replace(",", "")) * (multiplier or 1))


def _context_rows(lines: list[str], columns: tuple[str, ...]):
    in_table = False
    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            if in_table:
                break
            continue
        cells = [cell.strip().strip("*").strip() for cell in line.strip("|").split("|")]
        if not in_table:
            in_table = tuple(cell.casefold() for cell in cells) == columns
            if in_table:
                yield cells
        elif len(cells) == len(columns):
            yield cells


def parse_context(text: str) -> dict | None:
    """Extract totals, category rows and reported files from Claude Code's context report."""
    totals = _TOTALS.search(text)
    if totals is None:
        return None
    lines = text[totals.end():].splitlines()
    category_rows = _context_rows(lines, ("category", "tokens", "percentage"))
    if next(category_rows, None) is None:
        return None
    categories = []
    for name, count, percent in category_rows:
        if name and re.fullmatch(_COUNT, count) and re.fullmatch(rf"{_PERCENT}%", percent):
            categories.append({"name": name, "tokens": _tokens(count), "percent": float(percent[:-1])})
    used, window, percent = totals.groups()
    context = {"used": _tokens(used), "window": _tokens(window), "percent": float(percent), "categories": categories}
    file_rows = _context_rows(lines, ("type", "path", "tokens"))
    if next(file_rows, None) is not None:
        instructions = []
        memory = []
        for kind, path, count in file_rows:
            if kind and path and re.fullmatch(_COUNT, count):
                files = memory if kind.casefold() in {"automem", "teammem"} else instructions
                files.append(path.strip("`"))
        context.update(instructions=list(dict.fromkeys(instructions)), memory_files=list(dict.fromkeys(memory)))
    return context


def _control_response(request_id: str, response: dict) -> dict:
    return {"type": "control_response", "response": {
        "subtype": "success", "request_id": request_id, "response": response}}


def control_allow(request_id: str, updated_input: dict) -> dict:
    return _control_response(request_id, {"behavior": "allow", "updatedInput": updated_input})


def control_deny(request_id: str, message: str) -> dict:
    return _control_response(request_id, {"behavior": "deny", "message": message})


def user_line(text: str, attachments: list[dict] | None = None) -> dict:
    """A user turn. Attachments are content blocks (a picture, or a text file written out) sent after the text."""
    content = [{"type": "text", "text": text}, *attachments] if attachments else text
    return {"type": "user", "message": {"role": "user", "content": content}}
