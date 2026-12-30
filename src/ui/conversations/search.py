"""Search open and saved chats by title and visible text. Blocking: reads transcript files."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from src.ui.conversations.conversation_files import SESSION_ID, claude_dir
from src.ui.conversations.records import origin_of
from src.ui.conversations.recent import _bridge_started
from src.ui.conversations.history_events import history_events
from src.ui.conversations.transcript import saved_history
from src.ui.sandbox.place import is_sandbox
from src.ui.conversations.saved_rows import prompt_texts, queued_texts
from src.ui.conversations.transcript import (last_message_time, last_model, last_prompt, own_title, read_head,
                                             tail_rows)
from src.ui.providers.provider_models import infer_provider

# One transcript is read up to this much text, then marked partial. Bounded so a huge saved chat cannot stall a search.
_MAX_CHARS = 2_000_000
_MAX_HITS = 500
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


@dataclass
class Hit:
    """One visible line that matches, as plain text with its place in the conversation."""
    conversation_id: str
    message_id: str
    role: str
    text: str
    timestamp: float

    def as_dict(self) -> dict:
        return {"conversation_id": self.conversation_id, "message_id": self.message_id, "role": self.role,
                "text": self.text, "at": self.timestamp}


@dataclass
class Found:
    """One conversation that matched, with the reason and its hits."""
    id: str
    title: str
    cwd: str
    provider: str
    modified: float
    match: str  # "title", "text" or "both"
    partial: bool
    hits: list[Hit] = field(default_factory=list)
    error: str | None = None

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "cwd": self.cwd, "provider": self.provider,
                "modified": self.modified, "match": self.match, "partial": self.partial,
                "hits": [hit.as_dict() for hit in self.hits], "error": self.error}


def _message_rows(rows: list[dict]) -> list[dict]:
    """The visible rows of a saved conversation: the user's requests and the assistant's replies. A row of hidden
    reasoning, a sidechain, a tool payload or a compact summary is not one and is never searched."""
    visible = []
    for row in rows:
        if (row.get("isSidechain") or row.get("isMeta") or row.get("isCompactSummary")
                or not isinstance(row.get("message"), dict)):
            continue
        if row.get("type") not in ("user", "assistant"):
            continue
        visible.append(row)
    return visible


def _row_texts(row: dict) -> list[tuple[str, str]]:
    """The (block type, text) of a visible row's searchable text: the typed request, a queued line, or the answer."""
    typed = prompt_texts(row)
    if typed:
        return [("text", line) for line in typed if line]
    queued = queued_texts(row)
    if queued:
        return [("text", line) for line in queued if line]
    if row.get("type") != "assistant":
        return []
    content = row["message"].get("content")
    parts = []
    for block in content if isinstance(content, list) else []:
        # Only the answer's own words. Thinking and tool calls stay hidden, as they do in the chat.
        if isinstance(block, dict) and block.get("type") == "text" and str(block.get("text", "")).strip():
            parts.append(("text", str(block["text"])))
    return parts


def _stamp(value: object) -> float:
    if not isinstance(value, str):
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def search_conversation(path: Path, query: str) -> Found | None:
    """Whether one conversation matches the query, and the shown lines that hold it. Blocking, never raises."""
    try:
        cwd, head_title = read_head(path)
        tail = tail_rows(path)
        if not cwd or not (is_sandbox(cwd) or Path(cwd).is_dir()) or not _bridge_started(path):
            return None
        visible = history_events(saved_history(path.stem))
    except OSError:
        return None
    try:
        title = own_title(tail) or head_title or last_prompt(tail) or path.stem
        provider, _ = infer_provider({"model": last_model(tail), "origin": origin_of(path)})
        modified = last_message_time(tail, path.stat().st_mtime)
    except OSError:
        return None

    wanted = query.casefold()
    in_title = wanted in title.casefold()
    hits: list[Hit] = []
    seen: set[str] = set()
    partial = False
    total = 0
    number = 0
    for row in visible:
        if row.get("type") != "message":
            continue
        uid = row.get("message_id")
        message_id = uid if isinstance(uid, str) else ""
        when = _stamp(row.get("timestamp"))
        role = row.get("role")
        for block in row.get("blocks", []):
            if block.get("type") != "text":
                continue
            text = block.get("text") or ""
            number += 1
            total += len(text)
            if total > _MAX_CHARS:
                partial = True
                break
            if wanted not in text.casefold():
                continue
            key = f"{message_id}:{text}"
            if key in seen:
                continue
            seen.add(key)
            if len(hits) >= _MAX_HITS:
                partial = True
                break
            hits.append(Hit(path.stem, message_id or f"past-{role}-{number}", role,
                            _CONTROL.sub(" ", text)[:4000], when))
        if partial:
            break
    if not hits and not in_title:
        return None
    hits.sort(key=lambda hit: hit.timestamp)
    match = "both" if in_title and hits else ("title" if in_title else "text")
    return Found(path.stem, _CONTROL.sub(" ", title)[:200], cwd or "", provider or "", modified, match, partial, hits)


def searchable(session_ids: set[str]) -> list[Path]:
    """Every saved conversation on disk, newest first, minus the ones the open sessions already hold."""
    files: list[tuple[float, Path]] = []
    for path in claude_dir("projects").glob("*/*.jsonl"):
        if path.stem in session_ids or not SESSION_ID.fullmatch(path.stem) or path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    return [path for _, path in sorted(files, reverse=True)]


def open_rows(manager) -> list[tuple[str, str, str, str, float, list[dict]]]:
    """Each open session with the visible messages on its screen, for search: conversation id (the saved
    conversation id when it has one, else the session id), title, folder, provider, last activity and its message
    events. The saved copy of the same conversation is skipped."""
    rows = []
    for active in manager._sessions.values():
        session = active.session
        messages = [event for event in (*active.history, *active.ring)
                    if event.get("type") == "message" and event.get("role") in ("user", "assistant")]
        rows.append((session.claude_session_id or session.id, session.title, session.cwd, session.provider,
                     session.last_activity, messages))
    return rows


def live_hits(conversation_id: str, messages: list[dict], query: str) -> Found | None:
    """What one open session shows that matches: the user turns and answers already on its screen. A live copy is
    preferred over the saved one (the same conversation, fresher)."""
    wanted = query.casefold()
    hits: list[Hit] = []
    for message in messages:
        message_id = message.get("message_id")
        role = message.get("role")
        if role not in ("user", "assistant") or not isinstance(message_id, str):
            continue
        for block in message.get("blocks") or []:
            # Thinking and tool calls are hidden in the chat: they are not searched either.
            if not isinstance(block, dict) or block.get("type") != "text":
                continue
            text = str(block.get("text", ""))
            if text.strip() and wanted in text.casefold():
                hits.append(Hit(conversation_id, message_id, role, _CONTROL.sub(" ", text)[:4000], 0.0))
    return Found(conversation_id, "", "", "", 0.0, "text" if hits else "", False, hits) if hits else None


def matches_filters(found: Found, folder: str, provider: str) -> bool:
    """Whether a result passes the folder and provider filters. An empty filter matches everything."""
    if folder and found.cwd != folder:
        return False
    return not provider or found.provider == provider


def merge(saved: list[Found], live: list[Found], known_titles: dict[str, str]) -> list[Found]:
    """Saved and open copies of a conversation, keyed by id: the live copy wins and no id appears twice. A live row
    with no hits of its own stays only when its saved copy matched, so a title match is not lost while a session runs."""
    by_id = {found.id: found for found in saved}
    for found in live:
        saved_copy = by_id.get(found.id)
        if saved_copy is not None and saved_copy.hits and not found.hits:
            found.hits = saved_copy.hits
            found.match = saved_copy.match
            found.partial = found.partial or saved_copy.partial
        by_id[found.id] = found
    for found in by_id.values():
        if not found.title:
            found.title = known_titles.get(found.id, found.id)
        if not found.match:
            found.match = "title"
    return sorted(by_id.values(), key=lambda found: found.modified, reverse=True)
