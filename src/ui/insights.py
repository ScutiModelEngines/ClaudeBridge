"""Bounded local session insights; never return transcript or tool text."""
import json
import re
import shutil
from pathlib import Path, PurePosixPath

from src.ui.sandbox.forge_settings import native_path
from src.ui.sandbox.place import is_sandbox


def failure_class(content: object) -> str:
    text = str(content).lower()
    for name, pattern in (
        ("loop", r"claudebridge loop circuit|already ran 3 times"),
        ("quota", r"rate.limit|quota|resource.exhausted|\b429\b"),
        ("permission", r"permission denied|not authorized|access is denied|permission request"),
        ("timeout", r"timed? out|timeout|deadline exceeded"),
        ("missing_path", r"no such file|file not found|cannot find path"),
        ("invalid_input", r"invalid (argument|input)|schema validation|syntax error"),
    ):
        if re.search(pattern, text):
            return name
    return "other"


def relative_edit(cwd: str, value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    if is_sandbox(cwd):
        root = PurePosixPath(native_path(cwd))
        path = root / value
        return str(path.relative_to(root)) if path != root and path.is_relative_to(root) and ".." not in path.parts else None
    root = Path(cwd).resolve()
    try:
        path = (root / value).resolve()
        return str(path.relative_to(root)) if path != root and path.is_relative_to(root) else None
    except (OSError, ValueError):
        return None


def context_summary(context: dict) -> dict:
    summary = {**{key: context[key] for key in ("used", "window", "percent")},
               "mcp_percent": round(sum(row["percent"] for row in context.get("categories", [])
                                        if "mcp" in row["name"].lower()), 2)}
    for key in ("categories", "instructions", "memory_files", "tools"):
        if key in context:
            summary[key] = context[key]
    return summary


def predicted_chars(context: dict, chars: int) -> float:
    window = context.get("window", 0)
    return round(100 * (context.get("used", 0) + chars / 4) / window, 1) if window else 0


def predicted_percent(context: dict, text: str) -> float:
    return predicted_chars(context, len(text))


def summarize_rows(rows) -> dict:
    messages, tools, results = {}, set(), {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        msg = row.get("message")
        if not isinstance(msg, dict):
            continue
        if row.get("type") == "assistant":
            ident = msg.get("id") or row.get("uuid")
            usage = msg.get("usage")
            if isinstance(ident, str) and isinstance(usage, dict):
                messages[ident] = (str(msg.get("model", "unknown"))[:120], usage)
        for block in msg.get("content", []) if isinstance(msg.get("content"), list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and isinstance(block.get("id"), str):
                tools.add(block["id"])
            if block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str):
                results[block["tool_use_id"]] = failure_class(block.get("content")) if block.get("is_error") else None
    models, errors = {}, {}
    for model, usage in messages.values():
        entry = models.setdefault(model, {"messages": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0})
        entry["messages"] += 1
        for key in ("input_tokens", "output_tokens", "cache_read_input_tokens"):
            value = usage.get(key)
            if isinstance(value, int) and value >= 0:
                entry[key] += value
    for error in results.values():
        if error:
            errors[error] = errors.get(error, 0) + 1
    return {"models": models, "tool_calls": len(tools), "tool_errors": errors}


def recent_insights(projects: Path, limit: int = 30) -> dict:
    candidates = []
    for path in projects.glob("*/*.jsonl"):
        try:
            candidates.append((path.stat().st_mtime, path))
        except OSError:
            continue
    sessions = []
    for _, path in sorted(candidates, reverse=True)[:limit]:
        try:
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - 1024 * 1024))
                if stream.tell():
                    stream.readline()
                rows = []
                for line in stream:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        continue
            origin = path.with_suffix("") / "ccb-providers" / "origin"
            label = origin.read_text(encoding="utf-8").strip()[:80] if origin.is_file() else "unmarked"
            sessions.append({"origin": label, **summarize_rows(rows)})
        except OSError:
            continue
    return {"scope": "Recent local Claude Code transcripts (CLI/web, including unmarked sessions); last 1 MiB each. Model labels are reported labels, not router-selected models.", "sessions": sessions}


def diagnostics(root: Path, projects: Path) -> dict:
    return {"claude_cli": bool(shutil.which("claude")), "python": bool(shutil.which("python")),
            "session_guard": (root / "mods/session-guard/hooks/register.ts").is_file(),
            "transcript_directory": projects.is_dir(), "mcp_catalog": (root / "src/mcp_servers/catalog.py").is_file(),
            "router_model_capabilities": "unknown; managed by FreeRouter",
            "network_probes": "not run"}
