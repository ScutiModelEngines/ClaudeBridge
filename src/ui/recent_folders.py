"""The folders last chosen or used in the web UI, newest first, in folders.json."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

from src.ui.conversations.recent import recent_conversations
from src.ui.sandbox.place import is_sandbox
from src.ui.store import _read, _write

if TYPE_CHECKING:
    from src.ui.store import Store

LIMIT = 10


def _newest(folders: list) -> list[str]:
    """Each folder once, however it is written, up to the limit."""
    unique: dict[str, str] = {}
    for folder in folders:
        if isinstance(folder, str) and folder:
            unique.setdefault(folder if is_sandbox(folder) else os.path.normcase(os.path.abspath(folder)), folder)
    return list(unique.values())[:LIMIT]


class RecentFolders:
    def __init__(self, store: Store) -> None:
        self._store = store
        self._lock = Lock()

    async def list(self) -> list[str]:
        """Without the folders that are gone now."""
        return await asyncio.to_thread(self._existing)

    async def add(self, folder: str) -> None:
        await asyncio.to_thread(self._add, folder)

    def _existing(self) -> list[str]:
        with self._lock:
            folders = self._saved()
        return [folder for folder in folders if is_sandbox(folder) or Path(folder).is_dir()]

    def _add(self, folder: str) -> None:
        with self._lock:
            _write(self._path, _newest([folder, *self._saved()]))

    @property
    def _path(self) -> Path:
        return self._store.directory / "folders.json"

    def _saved(self) -> list[str]:
        """Before the first choice they come from the saved conversations."""
        if self._path.exists():
            return _newest(_read(self._path, []))
        folders = _newest([row["cwd"] for row in recent_conversations(set())])
        try:
            _write(self._path, folders)
        except OSError:
            pass  # read from the conversations again next time
        return folders
