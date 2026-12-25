"""The saved conversations that started on the bridge. Blocking."""
from __future__ import annotations

import re
from pathlib import Path

from src.ui.conversations.conversation_files import SESSION_ID, claude_dir
from src.ui.conversations.records import origin_of
from src.ui.conversations.transcript import last_message_time, last_model, last_prompt, own_title, read_head, tail_rows
from src.ui.providers.provider_ids import FREEMODELS_MODELS
from src.ui.providers.provider_models import infer_provider
from src.ui.sandbox.place import is_sandbox


def _bridge_started(path: Path) -> bool:
    """Whether a conversation started on the bridge, on any of its providers, as cli.bat's list decides: a router
    origin record, else a GPT model giving the first answer. Plain Claude conversations are not. Blocking."""
    if origin_of(path) is not None:
        return True
    with path.open("rb") as stream:
        for raw in stream:
            if b'"type":"assistant"' in raw:
                found = re.search(rb'"model":"([^"]+)"', raw)
                if found and found.group(1) != b"<synthetic>":
                    model = found.group(1)
                    return model.startswith(b"gpt-") or model.decode("utf-8", errors="replace") in FREEMODELS_MODELS
    return False


def recent_conversations(known: set[str], limit: int = 30) -> list[dict]:
    """The newest bridge conversations Claude Code saved on disk (cli.bat tabs), minus those the UI already has.
    Blocking."""
    files = []
    for path in claude_dir("projects").glob("*/*.jsonl"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    rows = []
    for modified, path in sorted(files, key=lambda item: item[0], reverse=True):
        if len(rows) >= limit * 2:  # newest by file time; the real order is decided below
            break
        if path.stem in known or not SESSION_ID.fullmatch(path.stem):
            continue
        try:
            cwd, title = read_head(path)
            tail = tail_rows(path)
            title = own_title(tail) or title or last_prompt(tail)
            if cwd and title and (is_sandbox(cwd) or Path(cwd).is_dir()) and _bridge_started(path):
                provider, tier = infer_provider({"model": last_model(tail), "origin": origin_of(path)})
                rows.append({"id": path.stem, "cwd": cwd, "title": title, "modified": last_message_time(tail, modified),
                             "provider": provider, "model": tier or last_model(tail)})
        except OSError:
            continue
    return sorted(rows, key=lambda row: row["modified"], reverse=True)[:limit]
