"""Session policy shared by native terminal and web stream adapters."""
import json
import os
import re
import shutil
from pathlib import Path

from src.request_map import PARALLEL_TOOL_HINT
from src.ui.project import project_context, project_hint
from src.ui.insights import failure_class, relative_edit
from src.ui.store import _read, _write

SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
DEFAULT_COMPACT = 85
COMPACT_THRESHOLDS = (0, *range(30, 101, 5))
# Claude Code's own execution deadline, with per-server overrides in the catalog.
RUNTIME_DEFAULTS = {"MCP_TOOL_TIMEOUT": "300000"}

# The task list of the Tasks block; cli.bat adds the same ask in its quiet view.
TASK_HINT = ("For every request that needs more than one tool call, create the tasks first, mark each one in "
              "progress when you start it and completed as soon as it is done. Before your final answer, "
              "check for tasks you finished that are still pending or in progress, including from earlier turns. "
              "Use TaskUpdate (or TodoWrite if that is the task tool available) to mark them completed. "
              "When a request depends on delegated work, wait for its result using the available tool before ending the turn. "
              "If you cannot retrieve the result, report that work as pending.")


LIFECYCLE_HINT = ("Never restart or stop ClaudeBridge from a tool call: it ends this session mid-task. "
                  "If the bridge must restart, tell the user to use the Restart bridge button in the web UI.")


def session_prompt(cwd: str, project: dict | None = None, provider: str | None = None) -> str:
    prompt = (f"{PARALLEL_TOOL_HINT} {TASK_HINT} {LIFECYCLE_HINT} "
              f"{project_hint(cwd, project if project is not None else project_context(cwd))}")
    if provider in ("omniroute", "freellmapi"):
        prompt += " Minimize repeated context sent to the router. Search before reading and avoid repeated reads unless the file may have changed."
    return prompt


def compact_due(threshold: int, percent: float, now: float, last_compact: float | None,
                *, busy: bool = False) -> bool:
    return bool(not busy and threshold and percent >= threshold and
                (last_compact is None or now - last_compact > 60))


def begin_checkpoint(checkpoint: dict, now: float) -> None:
    checkpoint.update(at=now, outcome="in_progress", turn_started_at=now)
    if checkpoint.get("active_tools"):
        checkpoint["previous_unfinished_tools"] = list(checkpoint["active_tools"].values())
    checkpoint["active_tools"] = {}


def finish_checkpoint(checkpoint: dict, now: float, outcome: str, session_id: str | None) -> None:
    checkpoint.update(at=now, outcome=outcome, claude_session_id=session_id)
    if checkpoint.get("active_tools"):
        checkpoint["previous_unfinished_tools"] = list(checkpoint["active_tools"].values())
    checkpoint["active_tools"] = {}


def task_counts(items) -> dict:
    return {status: sum(t.get("status") == status for t in items)
            for status in ("pending", "in_progress", "completed")}


def checkpoint_event(checkpoint: dict, candidates: dict, cwd: str, event: dict, now: float | None = None) -> bool:
    """Project live metadata without storing tool arguments or output."""
    kind = event["type"]
    if kind == "tool_use":
        ident = event["tool_use_id"]
        if now is not None:
            active = dict(checkpoint.get("active_tools", {}))
            active[ident] = {"name": str(event.get("name", "unknown"))[:120], "started_at": now}
            checkpoint["active_tools"] = dict(list(active.items())[-200:])
            checkpoint["last_activity_at"] = now
        if event.get("name") in ("Edit", "Write", "NotebookEdit"):
            arguments = event.get("input") or {}
            path = relative_edit(cwd, arguments.get("file_path") or arguments.get("notebook_path"))
            if path:
                candidates[ident] = path
        return now is not None
    if kind == "tool_result":
        ident = event["tool_use_id"]
        candidate = candidates.pop(ident, None)
        active = dict(checkpoint.get("active_tools", {}))
        running = active.pop(ident, None)
        checkpoint["active_tools"] = active
        if now is not None:
            checkpoint["last_activity_at"] = now
            if running:
                checkpoint["last_tool"] = {"name": running["name"], "duration_s": round(max(0, now - running["started_at"]), 2),
                                           "outcome": "error" if event.get("is_error") else "finished"}
        if event.get("is_error"):
            checkpoint["last_error_class"] = failure_class(event.get("content"))
            return True
        if candidate:
            checkpoint["confirmed_edits"] = list(dict.fromkeys([*checkpoint.get("confirmed_edits", []), candidate]))[-300:]
            return True
        return running is not None
    if kind == "todos":
        checkpoint["task_counts"] = task_counts(event["items"])
        return True
    return False


def live_health(checkpoint: dict, now: float) -> dict:
    """Elapsed time includes permission waiting; does not pretend a tool is cancellable."""
    return {"outcome": checkpoint.get("outcome", "unknown"),
            "active_tools": [{"id": ident, **tool, "elapsed_s": round(max(0, now - tool["started_at"]), 1),
                              "long_running": now - tool["started_at"] >= 120}
                             for ident, tool in checkpoint.get("active_tools", {}).items()],
            "last_tool": checkpoint.get("last_tool")}


def claude_dir(name: str = "") -> Path:
    """Claude Code's config folder (CLAUDE_CONFIG_DIR or ~/.claude), or one of its subfolders."""
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    root = Path(configured) if configured else Path.home() / ".claude"
    return root / name if name else root


def conversation_path(session_id: str | None, projects: Path | None = None) -> Path | None:
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        return None
    root = projects or claude_dir("projects")
    return next((path for path in root.glob(f"*/{session_id}.jsonl") if path.is_file()), None)


def save_title(session_id: str | None, title: str, projects: Path | None = None) -> None:
    """Name a saved conversation as /rename does, so the history, cli.bat and a reopened session show the name."""
    path = conversation_path(session_id, projects)
    if path is None:
        return
    times = path.stat()
    row = json.dumps({"type": "custom-title", "customTitle": title, "sessionId": session_id})
    with path.open("ab+") as file:
        if file.seek(0, 2):
            file.seek(-1, 2)
            if file.read(1) != b"\n":
                row = "\n" + row  # a stopped process can leave half a line
        file.write(row.encode("utf-8") + b"\n")
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))  # naming is not activity: the newest-first order stays


def move_conversation(session_id: str | None, cwd: str, projects: Path | None = None) -> None:
    """Move a conversation (transcript and its sidecar folder) to the Claude Code project of another folder, so --resume finds it there."""
    source = conversation_path(session_id, projects)
    if source is None:
        return
    # shortcut: Claude Code hashes folder names past ~200 characters; such a path keeps its old project, when it matters.
    target = source.parent.parent / re.sub(r"[^A-Za-z0-9]", "-", cwd)
    if target == source.parent:
        return
    target.mkdir(parents=True, exist_ok=True)
    sidecar = source.with_suffix("")
    if sidecar.is_dir():
        shutil.move(str(sidecar), str(target / sidecar.name))
    shutil.move(str(source), str(target / source.name))


def conversation_state(path: Path) -> dict:
    return _read(path.with_suffix("") / "ccb-session.json", {})


def save_conversation_state(path: Path, state: dict) -> None:
    _write(path.with_suffix("") / "ccb-session.json", state)


def mirror_conversation_state(path: Path, checkpoint: dict, threshold: int, compacted_at: float | None = None) -> None:
    state = conversation_state(path)
    state.update(checkpoint=checkpoint, auto_compact=threshold)
    if compacted_at is not None:
        state["compacted_at"] = compacted_at
    save_conversation_state(path, state)
