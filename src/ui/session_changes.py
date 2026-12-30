"""The files a session's successful edits touched, grouped by path. Pure, except `file_sizes`."""
from __future__ import annotations

from pathlib import Path

from src.ui.insights import relative_edit
from src.ui.sandbox.place import is_sandbox

EDIT_TOOLS = ("Edit", "Write", "NotebookEdit")
MAX_FILE_BYTES = 512 * 1024  # a bigger file gets a summary, not a diff
MAX_HUNKS = 200


def _shown(path: str) -> str:
    """One path spelling for both sides: the checkpoint saves forward slashes, Windows paths do not."""
    return path.replace("\\", "/")


def _content_of(input: object) -> tuple[str | None, str | None]:
    """The before and after text of one edit call, or (None, None) when it records no such text."""
    if not isinstance(input, dict):
        return None, None
    before = input.get("old_string")
    after = input.get("new_string", input.get("content"))
    return (before if isinstance(before, str) else None,
            after if isinstance(after, str) else None)


def _turn_key(event: dict) -> str:
    """The turn an edit belongs to, from whatever marker the event carries, else "unknown"."""
    for key in ("turn", "turn_id", "user_message_id", "message_id"):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    return "unknown"


def edit_events(ring: list[dict]) -> list[dict]:
    """The successful Edit/Write/NotebookEdit calls of a session, each tagged with the user turn it followed.

    A tool_use is successful when a later tool_result for it is not an error; a turn is the newest user
    message seen before the call, so the panel can link an edit back to the question that asked for it."""
    candidates: dict[str, dict] = {}
    results: dict[str, bool] = {}
    turn = "unknown"
    for event in ring:
        kind = event.get("type")
        if kind == "message" and event.get("role") == "user" and isinstance(event.get("message_id"), str):
            turn = event["message_id"]
        elif kind == "tool_use" and event.get("name") in EDIT_TOOLS:
            candidates[str(event.get("tool_use_id", ""))] = {**event, "turn": turn}
        elif kind == "tool_result":
            results[str(event.get("tool_use_id", ""))] = not event.get("is_error")
    return [event for ident, event in candidates.items() if results.get(ident)]


def _hunk(before: str | None, after: str | None, turn: str, tool_use_id: str) -> dict | None:
    """Line counts and whether both sides were recorded. Contents never leave this function."""
    if before is None and after is None:
        return None
    return {"turn": turn, "tool_use_id": tool_use_id,
            "added": len(after.splitlines()) if after is not None else None,
            "removed": len(before.splitlines()) if before is not None else None,
            "recorded": before is not None and after is not None}


def collect_edits(cwd: str, edits: list[dict]) -> dict[str, dict]:
    """Group recorded successful edits by path. `edits` are tool_use events already confirmed by a result."""
    files: dict[str, dict] = {}
    for event in edits:
        if not isinstance(event, dict) or event.get("name") not in EDIT_TOOLS:
            continue
        input = event.get("input") or {}
        if not isinstance(input, dict):
            continue
        found = relative_edit(cwd, input.get("file_path") or input.get("notebook_path"))
        if found is None:
            continue
        path = _shown(found)
        turn = _turn_key(event)
        entry = files.setdefault(path, _entry(path, "full"))
        hunk = _hunk(*_content_of(input), turn, str(event.get("tool_use_id", "")))
        if hunk is not None:
            entry["hunks"].append(hunk)
            entry["added"] += hunk["added"] or 0
            entry["removed"] += hunk["removed"] or 0
            if not hunk["recorded"]:
                entry["coverage"] = "partial"
        if turn not in entry["turns"]:
            entry["turns"].append(turn)
    return files


def _entry(path: str, coverage: str) -> dict:
    return {"path": path, "added": 0, "removed": 0, "turns": [], "hunks": [],
            "gaps": [], "coverage": coverage}


def confirmed_paths(paths: object) -> list[str]:
    """The checkpoint's confirmed edits, which carry a path but no before/after text: an evidence gap."""
    seen: list[str] = []
    for value in paths if isinstance(paths, list) else []:
        if isinstance(value, str) and value:
            shown = _shown(value)
            if shown not in seen:
                seen.append(shown)
    return seen


def merge_confirmed(files: dict[str, dict], paths: list[str]) -> None:
    """A confirmed path with no recorded hunk keeps its counts unknown and is flagged as a gap."""
    for path in paths:
        entry = files.setdefault(path, _entry(path, "unknown"))
        if not entry["hunks"]:
            entry["coverage"] = "unknown"
            if "no_recorded_edit" not in entry["gaps"]:
                entry["gaps"].append("no_recorded_edit")


def mark_overlaps(files: dict[str, dict]) -> None:
    """One path touched by more than one turn: the hunks are not a single change."""
    for entry in files.values():
        if len(entry["turns"]) > 1 and "edited_more_than_once" not in entry["gaps"]:
            entry["gaps"].append("edited_more_than_once")


def file_sizes(cwd: str, files: list[dict]) -> None:
    """Size and reason notes, read only inside the workspace root. Never returns file contents."""
    for entry in files:
        entry.update(size=None, external=None, reason=None)
    if is_sandbox(cwd):
        for entry in files:
            entry["reason"] = "remote"
        return
    root = Path(cwd).resolve()
    for entry in files:
        real = _inside(root, entry["path"])
        if real is None:
            # The path left the workspace, so what its recorded edit did cannot be verified here.
            entry["reason"] = "outside_workspace"
            entry["external"] = True
            continue
        try:
            size = real.stat().st_size
        except OSError:
            # Recorded as edited, now gone: the workspace moved on since the edit was recorded.
            entry["reason"] = "missing"
            entry["external"] = True
            continue
        entry["size"] = size
        entry["reason"] = "large" if size > MAX_FILE_BYTES else None


def _inside(root: Path, path: str) -> Path | None:
    """A real path inside the root, with symlink escapes refused."""
    try:
        real = (root / path).resolve()
    except (OSError, ValueError):
        return None
    return real if real != root and real.is_relative_to(root) and not real.is_symlink() else None


def summarize(session_id: str, cwd: str, checkpoint: dict, edits: list[dict]) -> dict:
    files = collect_edits(cwd, edits)
    merge_confirmed(files, confirmed_paths(checkpoint.get("confirmed_edits", [])))
    mark_overlaps(files)
    def allowed(path: str) -> bool:
        parts = _shown(path).lower().split("/")
        return not any(p in ("..", "secrets", ".secrets", ".ssh") or p.startswith(".env")
                       or p.endswith((".key", ".pem", ".pfx")) for p in parts)
    ordered = sorted((entry for entry in files.values() if allowed(entry["path"])), key=lambda entry: entry["path"])
    for entry in ordered:
        entry["hunks"] = entry["hunks"][:MAX_HUNKS]
    file_sizes(cwd, ordered)
    for entry in ordered:
        if entry["reason"] in ("outside_workspace", "large"):
            entry["hunks"] = []
    return {"session_id": session_id, "cwd": cwd, "scope": "remote" if is_sandbox(cwd) else "local",
            "outcome": checkpoint.get("outcome", "unknown"),
            "counts": {"files": len(ordered), "added": sum(f["added"] for f in ordered),
                       "removed": sum(f["removed"] for f in ordered)},
            "files": ordered}
