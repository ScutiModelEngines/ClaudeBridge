"""Browser events for a saved conversation."""
from __future__ import annotations

import re

from src.ui.conversations.saved_rows import prompt_texts, queued_texts, with_attachment_note
from src.ui.events import MapState, tool_result_events, tool_use_events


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
        if not row.get("isCompactSummary") and prompt_texts(row):
            cleared = state.reset_tasks()
            if cleared is not None:
                events.append(cleared)
        for text in queued_texts(row):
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
                    events.extend(tool_use_events(block, state))
        elif row.get("type") == "user":
            after_assistant = False
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            events.extend(tool_result_events(content, state, row.get("toolUseResult", row.get("tool_use_result"))))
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
