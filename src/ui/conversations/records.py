"""What the bridge writes beside a conversation file: its origin, who answered, and the closing line of each turn. Blocking."""
from __future__ import annotations

import json
from pathlib import Path

from src.ui.conversations.conversation_files import claude_dir
from src.ui.providers.provider_ids import ORIGIN_NAMES, ORIGINS

_TURNS_FILE = "ccb-turns.jsonl"


def mark_origin(provider: str, claude_session_id: str | None) -> None:
    """Records the router a conversation ran on, as cli.bat does, so the saved-conversation list knows it started
    here (a router model is not a GPT model, so the list cannot tell otherwise). Blocking; a missing file is skipped."""
    name = ORIGIN_NAMES.get(provider)
    if not name or not claude_session_id:
        return
    for transcript in claude_dir("projects").glob(f"*/{claude_session_id}.jsonl"):
        folder = transcript.with_suffix("") / "ccb-providers"
        try:
            if not (folder / "origin").exists():
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "origin").write_text(name, encoding="utf-8")
        except OSError:
            pass


def record_answer(folder: Path | None, claude_session_id: str, name: str, uuid: str,
                  model: str) -> Path | None:
    """Writes the origin file and one answer's provider and model, as the provider-picker mod does in cli.bat
    sessions. Returns the conversation's record folder for the next call. Blocking; never raises."""
    try:
        if folder is None:
            transcript = next(claude_dir("projects").glob(f"*/{claude_session_id}.jsonl"), None)
            if transcript is None:
                return None
            folder = transcript.with_suffix("") / "ccb-providers"
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / "origin").exists():
            (folder / "origin").write_text(name, encoding="utf-8")
        (folder / f"{uuid}.json").write_text(json.dumps({"provider": name, "model": model}), encoding="utf-8")
    except OSError:
        pass
    return folder


def record_turn(claude_session_id: str, uuid: str, done: dict) -> None:
    """Saves the closing line of one turn (times, provider, models, speeds; no text) under the transcript row of its
    last answer, so `saved_history` can show it again. Blocking; never raises."""
    try:
        for transcript in claude_dir("projects").glob(f"*/{claude_session_id}.jsonl"):
            folder = transcript.with_suffix("")
            folder.mkdir(exist_ok=True)
            with (folder / _TURNS_FILE).open("a", encoding="utf-8") as file:
                file.write(json.dumps({"uuid": uuid, "done": done}) + "\n")
    except OSError:
        pass


def origin_of(path: Path) -> str | None:
    """The router a conversation started on, from the record cli.bat keeps next to it."""
    try:
        name = (path.with_suffix("") / "ccb-providers" / "origin").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return ORIGINS.get(name)


def saved_turns(transcript: Path) -> dict[str, dict]:
    """Closing lines by the transcript row they belong to (`record_turn`). Blocking."""
    turns = {}
    try:
        for line in (transcript.with_suffix("") / _TURNS_FILE).read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                turns[row["uuid"]] = row["done"]
            except (ValueError, KeyError, TypeError):
                continue
    except (OSError, UnicodeDecodeError):
        pass
    return turns
