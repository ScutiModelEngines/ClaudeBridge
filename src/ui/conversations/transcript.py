"""Reads one conversation file that Claude Code saved. Blocking."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from src.ui.conversations.conversation_files import claude_dir, conversation_path
from src.ui.conversations.records import origin_of, saved_turns
from src.ui.conversations.saved_rows import active_rows
from src.ui.titles import TITLE_LIMIT, is_rough, short_title


def read_head(path: Path) -> tuple[str | None, str | None]:
    """Folder and first user message of a Claude Code conversation file. Reads only its first 64 KB."""
    cwd = title = None
    with path.open("rb") as file:
        lines = file.read(65536).split(b"\n")[:80]
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        cwd = cwd or (row.get("cwd") if isinstance(row.get("cwd"), str) else None)
        message = row.get("message")
        if not title and row.get("type") == "user" and not row.get("isMeta") and isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, list):
                content = next((part.get("text") for part in content
                                if isinstance(part, dict) and part.get("type") == "text"), None)
            # Text that starts with "<" is a command notice, not what the user typed.
            if isinstance(content, str) and content.strip() and not content.lstrip().startswith("<"):
                title = short_title(content) or None
    return cwd, title


def tail_rows(path: Path) -> list[dict]:
    """The rows in the last 128 KB of a conversation file, newest first. Blocking."""
    with path.open("rb") as file:
        end = file.seek(0, 2)
        file.seek(max(0, end - 131072))
        lines = file.read().split(b"\n")
    rows = []
    for line in reversed(lines[1:] if end > 131072 else lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def carried_totals(session_id: str) -> dict | None:
    """The cost and token totals a resumed Claude Code goes on counting from: empty when it saved none, None when the
    conversation is not on this computer. Blocking."""
    path = conversation_path(session_id)
    if path is None:
        return None
    totals: dict = {}
    with path.open("rb") as file:
        for line in file:
            if b'"cost-state"' in line[:64]:
                try:
                    totals = json.loads(line)
                except ValueError:
                    continue
    return totals


def own_title(rows: list[dict]) -> str | None:
    """A name from /rename or the web UI, else the title a model wrote. A name cut from a prompt does not count."""
    for kind, key in (("custom-title", "customTitle"), ("ai-title", "aiTitle")):
        for row in rows:
            if row.get("type") == kind and isinstance(row.get(key), str):
                text = re.sub(r"[\x00-\x20\x7f-\x9f]+", " ", row[key]).strip()
                if text and not is_rough(text):
                    return text[:TITLE_LIMIT].rstrip()
                break
    return None


def last_prompt(rows: list[dict]) -> str | None:
    return next((short_title(row["lastPrompt"]) or None for row in rows
                 if row.get("type") == "last-prompt" and isinstance(row.get("lastPrompt"), str)), None)


def last_model(rows: list[dict]) -> str | None:
    """The model of the newest answer in a conversation (rows newest first), None when it has none."""
    for row in rows:
        message = row.get("message")
        if (row.get("type") == "assistant" and isinstance(message, dict)
                and isinstance(message.get("model"), str) and message["model"] != "<synthetic>"):
            return message["model"]
    return None


def last_message_time(rows: list[dict], fallback: float) -> float:
    """When the newest request or response of a conversation was written. Claude Code also rewrites titles and
    other rows on open, which touch the file without anyone talking, so the file time alone misleads."""
    for row in rows:
        if row.get("type") in ("user", "assistant") and isinstance(row.get("timestamp"), str):
            try:
                return datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
    return fallback


def resume_info(session_id: str) -> dict | None:
    """What a saved conversation used last: folder, model, permission mode and router. Blocking."""
    for path in claude_dir("projects").glob(f"*/{session_id}.jsonl"):
        cwd, first = read_head(path)
        tail = tail_rows(path)
        own = own_title(tail)
        mode = next((row["permissionMode"] for row in tail if isinstance(row.get("permissionMode"), str)), None)
        return {"cwd": cwd, "model": last_model(tail), "permission_mode": mode, "origin": origin_of(path),
                "title": own or first or last_prompt(tail), "auto_title": own is None}
    return None


def saved_history(session_id: str) -> list[dict]:
    """The saved conversation rows in transcript order; the last answer of a turn carries its closing line as
    `ccbTurn`. Blocking."""
    for path in claude_dir("projects").glob(f"*/{session_id}.jsonl"):
        rows = []
        turns = saved_turns(path)
        with path.open("rb") as file:
            for line in file:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    if row.get("uuid") in turns:
                        row["ccbTurn"] = turns[row["uuid"]]
                    rows.append(row)
        return active_rows(rows)
    return []
