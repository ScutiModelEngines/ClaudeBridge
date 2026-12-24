"""The checkpoint of a session: what its turn is doing and what it changed. Pure."""
from src.ui.insights import failure_class, relative_edit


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
