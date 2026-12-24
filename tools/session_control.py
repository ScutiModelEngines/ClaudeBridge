"""Native Claude Code adapter for the shared session policy.

Run directly from the bridge's virtual environment; only metadata is passed between processes.
"""
import argparse
import asyncio
import http.client
import json
import re
import sys
from pathlib import Path
from time import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui.context_report import parse_context
from src.ui.conversations.history_events import history_events
from src.ui.insights import context_summary, diagnostics, recent_insights, summarize_rows, predicted_chars
from src.ui.project import project_context
from src.ui.session_policy import (COMPACT_THRESHOLDS, DEFAULT_COMPACT, begin_checkpoint,
                                   checkpoint_event, compact_due, finish_checkpoint, session_prompt,
                                   conversation_state, save_conversation_state, live_health, RUNTIME_DEFAULTS,
                                   claude_dir)

PROJECTS = claude_dir("projects")


def transcript_path(value: str, projects: Path = PROJECTS) -> Path:
    path = Path(value).resolve()
    if (path.suffix != ".jsonl" or not path.is_relative_to(projects.resolve())
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", path.stem)):
        raise ValueError("Invalid native conversation path.")
    return path


def tail_rows(path: Path) -> list[dict]:
    rows = []
    try:
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 1024 * 1024))
            if stream.tell():
                stream.readline()
            for line in stream:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        rows.append(row)
                except ValueError:
                    continue
    except OSError:
        pass
    return rows


def native_event(path: Path, cwd: str, event: dict, now: float) -> dict:
    """Persist locally without needing a running web server. Transcript remains authoritative."""
    saved = conversation_state(path)
    checkpoint = saved.setdefault("checkpoint", {})
    action = event.get("action", "health")
    if action == "threshold":
        threshold = event.get("threshold")
        if type(threshold) is not int or threshold not in COMPACT_THRESHOLDS:
            raise ValueError("Threshold must be 0 or 30 to 100 in steps of 5.")
        saved["auto_compact"] = threshold
    threshold = saved.setdefault("auto_compact", DEFAULT_COMPACT)
    if action == "start":
        if checkpoint.get("outcome") == "in_progress":
            checkpoint["previous_outcome"] = "possibly_interrupted"
        begin_checkpoint(checkpoint, now)
        saved.pop("edit_candidates", None)
    if action == "tool":
        # Persist only the tool name, timing, confirmed relative path, and outcome.
        candidates = saved.setdefault("edit_candidates", {})
        checkpoint_event(checkpoint, candidates, cwd, event["event"], now)
    if action in ("finish", "health"):
        rows = tail_rows(path)
        candidates = {}
        for item in history_events(rows):
            checkpoint_event(checkpoint, candidates, cwd, item)
        saved["metrics"] = summarize_rows(rows)
        if action == "finish":
            saved.pop("edit_candidates", None)
            finish_checkpoint(checkpoint, now, "interrupted" if event.get("aborted") else "finished", path.stem)
    summary = event.get("context")
    if isinstance(summary, dict):
        used, window = summary.get("used"), summary.get("window")
        if type(used) is int and type(window) is int and used >= 0 and window > 0:
            old = checkpoint.get("context", {})
            checkpoint["context"] = {**({"mcp_percent": old["mcp_percent"], "mcp_measured_at": old.get("mcp_measured_at")} if "mcp_percent" in old else {}),
                                     "used": used, "window": window, "percent": round(100 * used / window, 1)}
    if action == "context_report":
        parsed = parse_context(event.get("report", ""))
        if parsed:
            checkpoint["context"] = {**context_summary(parsed), "mcp_measured_at": now}
    context = checkpoint.get("context", {})
    if action == "compact_attempt":
        saved["compacted_at"] = now
    due = action == "finish" and not event.get("aborted") and compact_due(threshold, context.get("percent", 0), now, saved.get("compacted_at"))
    if due:
        # Claim the cooldown before the terminal invokes the native command (including failed attempts).
        saved["compacted_at"] = now
    predicted = saved.get("predicted_percent")
    chars = event.get("chars", 0)
    if action == "start" and context.get("window") and type(chars) is int and chars >= 0:
        predicted = predicted_chars(context, chars)
    saved["predicted_percent"] = predicted
    save_conversation_state(path, saved)
    return {**saved, "compact_due": due, "health": live_health(checkpoint, now),
            "scope": "Native transcript checkpoint; last 1 MiB sampled. In-progress may be an active or interrupted turn."}


def workflow_request(session_id: str, request: dict, port: int) -> object:
    """Same HTTP workflow controller as browser; never route provider traffic through this client."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", session_id) or not 1 <= port <= 65535:
        raise ValueError("Invalid local workflow destination.")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=25)
    try:
        conn.request("POST", f"/web/api/terminal/{session_id}/workflow", json.dumps(request),
                     {"Content-Type": "application/json", "X-Bridge-UI": "1"})
        response = conn.getresponse()
        result = json.loads(response.read())
        if response.status >= 400:
            raise ValueError(result.get("error", {}).get("message", "Workflow request failed."))
        return result
    except OSError:
        raise ValueError("Local bridge is offline. Start it with setup.bat start.") from None
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["launch", "event", "workflow", "analytics", "diagnostics", "mcp"])
    parser.add_argument("payload", nargs="?", default="{}")
    parser.add_argument("--provider")
    args = parser.parse_args()
    data = {} if args.action == "launch" else json.loads(args.payload)
    if args.action == "launch":
        cwd = args.payload
        project = project_context(cwd)
        result = {"project": project, "prompt": session_prompt(cwd, project, args.provider), "environment_defaults": RUNTIME_DEFAULTS}
    elif args.action == "analytics":
        result = recent_insights(PROJECTS)
    elif args.action == "diagnostics":
        result = diagnostics(ROOT, PROJECTS)
    elif args.action == "mcp":
        from src.mcp_servers.catalog import set_enabled, states_with_descriptors
        if data.get("action") in ("enable", "disable"):
            try:
                set_enabled(data["server_id"], data["action"] == "enable")
            except KeyError:
                raise ValueError("Unknown MCP server.") from None
        result = {"scope": "Built-in tool descriptors, estimated tokens; switch changes apply to new sessions.",
                  "servers": asyncio.run(states_with_descriptors())}
    else:
        path = transcript_path(data.pop("transcript"))
        if args.action == "event":
            result = native_event(path, data.pop("cwd"), data, time())
        else:
            port = int(data.pop("port", 29654))
            result = workflow_request(path.stem, data, port)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError):
        exc = sys.exc_info()[1]
        print(json.dumps({"error": str(exc) if isinstance(exc, ValueError) else "Local session operation failed."}))
        sys.exit(1)
