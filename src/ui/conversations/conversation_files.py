"""Where Claude Code keeps a conversation, and the shared state beside it. Blocking."""
import json
import os
import re
import shutil
from pathlib import Path

from src.ui.store import _read, _write

SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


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
