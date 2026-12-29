"""Persist web UI settings and the session index in local JSON files."""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TypeVar

DEFAULT_SETTINGS = {
    "default_provider": "codex",
    "default_model": "sonnet",
    "default_effort": "medium",
    "default_permission_mode": "default",
    "default_cwd": "",
    "auto_provider": "",  # with auto_model: what picks the tier while Auto is on; empty is the chat's own Light tier
    "auto_model": "",
}
JsonContainer = TypeVar("JsonContainer", dict, list)


def _finite_number(text: str) -> float | None:
    number = float(text)
    return number if math.isfinite(number) else None


def _read(path: Path, default: JsonContainer) -> JsonContainer:
    try:
        value = json.loads(path.read_bytes(), parse_float=_finite_number, parse_constant=_finite_number)
    except (OSError, ValueError, RecursionError):
        return default
    return value if isinstance(value, type(default)) else default


def _write(path: Path, value: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file:
            json.dump(value, file, indent=2, allow_nan=False)
        os.replace(temporary, path)  # Windows needs the handle closed before replacing the target.
    finally:
        temporary.unlink(missing_ok=True)


class Store:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._settings = directory / "settings.json"
        self._sessions = directory / "sessions.json"
        self._workflows = directory / "workflows.json"
        # Hold the lock in the worker so request cancellation cannot interrupt a transaction.
        self._lock = Lock()

    async def settings(self) -> dict:
        return await asyncio.to_thread(self._read_settings)

    def _read_settings(self) -> dict:
        with self._lock:
            return {**DEFAULT_SETTINGS, **_read(self._settings, {})}

    async def save_settings(self, settings: dict) -> None:
        await asyncio.to_thread(self._save_settings, settings)

    def _save_settings(self, settings: dict) -> None:
        with self._lock:
            _write(self._settings, {**_read(self._settings, {}), **settings})

    def _session_index(self) -> list[dict]:
        return [session for session in _read(self._sessions, [])
                if isinstance(session, dict) and isinstance(session.get("id"), str)]

    async def sessions(self) -> list[dict]:
        return await asyncio.to_thread(self._read_sessions)

    def _read_sessions(self) -> list[dict]:
        with self._lock:
            return self._session_index()

    async def save_session(self, session: dict) -> None:
        await asyncio.to_thread(self._change_session, session["id"], session)

    async def remove_session(self, id: str) -> None:
        await asyncio.to_thread(self._change_session, id, None)

    def _change_session(self, session_id: str, session: dict | None) -> None:
        with self._lock:
            index = {entry["id"]: entry for entry in self._session_index()}
            if session is None:
                if index.pop(session_id, None) is None:
                    return
            else:
                index[session_id] = session
            _write(self._sessions, list(index.values()))

    async def workflows(self) -> dict:
        def read():
            with self._lock:
                return _read(self._workflows, {})
        return await asyncio.to_thread(read)

    async def workflow(self, session_id: str) -> list[dict]:
        def read():
            with self._lock:
                return _read(self._workflows, {}).get(session_id, [])
        return await asyncio.to_thread(read)

    async def save_workflow(self, session_id: str, tasks: list[dict]) -> None:
        def save():
            with self._lock:
                plans = _read(self._workflows, {})
                plans[session_id] = tasks
                _write(self._workflows, plans)
        await asyncio.to_thread(save)
