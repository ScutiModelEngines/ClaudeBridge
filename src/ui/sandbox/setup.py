"""Makes a sandbox ready for a session."""
from __future__ import annotations

import asyncio
from collections import defaultdict

from src.ui.sandbox.connection import ask
from src.ui.sandbox.place import Place
from src.ui.sandbox.version import CLAUDE_CODE

_INSTALL_SECONDS = 300
_installing: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def prepared(place: Place, *, update: bool = False) -> dict:
    """What the sandbox says about itself, after installing Claude Code if it has none, or another version with `update`."""
    async with _installing[place.sandbox]:
        answer, _ = await ask(place, "look")
        version = answer.get("claude")
        if not version or (update and version != CLAUDE_CODE):
            installed, _ = await ask(place, "install", wait=_INSTALL_SECONDS, version=CLAUDE_CODE)
            answer = {**answer, **installed}
        return answer
