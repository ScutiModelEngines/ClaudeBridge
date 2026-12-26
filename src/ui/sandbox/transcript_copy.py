"""Keeps a copy of a sandbox's conversation where the history of this computer looks for it. Blocking."""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

from src.ui.conversations.conversation_files import SESSION_ID, claude_dir, conversation_path
from src.ui.sandbox.place import WORKSPACE, Place
from src.ui.store import _read, _write


def _offset_file(transcript: Path) -> Path:
    return transcript.with_suffix("") / "ccb-forge.json"


class TranscriptCopy:
    def __init__(self, place: Place, root: str = str(WORKSPACE)) -> None:
        self._place = place
        self._root = PurePosixPath(root)
        self._folder = claude_dir("projects") / re.sub(r"[^A-Za-z0-9]", "-", place.uri)

    def known(self, session_id: str | None) -> dict:
        """What the copy already has, for the agent to go on from."""
        path = conversation_path(session_id)
        if path is None or path.parent != self._folder:
            return {}
        end = _read(_offset_file(path), {}).get("end")
        return {"id": session_id, "offset": end} if type(end) is int and end >= 0 else {}

    def add(self, head: dict, rows: bytes) -> None:
        """The sandbox is not trusted: it may only add to conversations that are its own."""
        session_id, start, end = head.get("id"), head.get("start"), head.get("end")
        if (not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id)
                or type(start) is not int or type(end) is not int):
            return
        path = self._folder / f"{session_id}.jsonl"
        other = conversation_path(session_id)
        if other is not None and other != path:
            return
        self._folder.mkdir(parents=True, exist_ok=True)
        with path.open("wb" if start == 0 else "ab") as file:
            file.writelines(self._here(row) for row in rows.splitlines(keepends=True))
        _write(_offset_file(path), {"end": end})

    def _here(self, row: bytes) -> bytes:
        """The row with its folder named as this computer knows it."""
        if b'"cwd"' not in row:
            return row
        try:
            value = json.loads(row)
            cwd = value["cwd"]
        except (ValueError, KeyError, TypeError):
            return row
        if not isinstance(cwd, str) or not cwd.startswith("/"):
            return row
        path = PurePosixPath(cwd)
        folder = WORKSPACE / path.relative_to(self._root) if path.is_relative_to(self._root) else WORKSPACE
        return json.dumps({**value, "cwd": Place(self._place.sandbox, str(folder)).uri}).encode() + b"\n"
