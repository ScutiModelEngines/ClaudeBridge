"""FreeModels pinned named models: which named models the picker lists above the unpinned ones."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

import anyio

from src.freemodels_choices import DEFAULT_PINNED, TIERS, _SLUG


class PinnedModels:
    """Pinned named-model slugs. Never saved yet means the maintained named models are pinned."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / "freemodels_pinned.json"
        self._lock = asyncio.Lock()

    def _read_sync(self) -> list[str]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            items = raw["pinned"]
        except (OSError, ValueError, KeyError, TypeError):
            return list(DEFAULT_PINNED)
        if not isinstance(items, list):
            return list(DEFAULT_PINNED)
        return [item for item in dict.fromkeys(items) if isinstance(item, str) and _SLUG.match(item)]

    def _write_sync(self, items: list[str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self._path.parent, prefix=self._path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump({"pinned": items}, file, separators=(",", ":"))
            os.replace(name, self._path)
        except BaseException:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise

    async def get(self) -> list[str]:
        async with self._lock:
            return await asyncio.to_thread(self._read_sync)

    async def set(self, choice: str, pinned: bool) -> list[str]:
        if choice in TIERS or not _SLUG.match(choice):
            raise ValueError("Only a named model can be pinned.")
        async with self._lock:
            items = await asyncio.to_thread(self._read_sync)
            items = [item for item in items if item != choice]
            if pinned:
                items.append(choice)
            await anyio.to_thread.run_sync(self._write_sync, items)
            return items
