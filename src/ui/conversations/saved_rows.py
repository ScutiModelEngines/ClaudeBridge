"""The rows of a saved conversation: what the user typed, the current branch and where a request can be rewound to."""
from __future__ import annotations

import re

_ATTACHED = re.compile(r"\n\n\[Attached: [^\n]*\]$")


def with_attachment_note(text: str, attached: list[str]) -> str:
    """Append the note that names a shown request's attachments."""
    if not attached:
        return text
    return text + ("\n\n" if text else "") + "[Attached: " + ", ".join(attached) + "]"


def typed_text(shown: str) -> str:
    """A shown request without the note that names its attachments."""
    return _ATTACHED.sub("", shown)


def prompt_texts(row: dict) -> list[str]:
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


def queued_texts(row: dict) -> list[str]:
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
                and any(prompt_texts(later) for later in kept[position + 1:])):
            del kept[position + 1:]
        if isinstance(row.get("uuid"), str):
            at[row["uuid"]] = len(kept)
        kept.append(row)
    return kept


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
        steered = queued_texts(rows[index])
        if not wanted.intersection(steered or prompt_texts(rows[index])):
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
