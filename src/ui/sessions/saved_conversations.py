"""The saved rows of past conversations, and their replay in a reopened session."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from src.ui.conversations.history_events import history_events
from src.ui.sessions.active_session import ActiveSession

ReadHistory = Callable[[str], list[dict]]


class SavedConversations:
    def __init__(self, read: ReadHistory | None) -> None:
        self._read = read
        self.close_turns: Callable[[str, list[dict]], Awaitable[None]] | None = None  # past_turns.close_turns

    @property
    def available(self) -> bool:
        return self._read is not None

    async def rows(self, claude_session_id: str) -> list[dict]:
        return await asyncio.to_thread(self._read, claude_session_id) if self._read else []

    async def closed_rows(self, claude_session_id: str, read: ReadHistory | None = None) -> list[dict]:
        """The saved rows, each turn with its closing line."""
        rows = await asyncio.to_thread(read or self._read, claude_session_id)
        if self.close_turns is not None:
            await self.close_turns(claude_session_id, rows)
        return rows

    async def restore(self, active: ActiveSession) -> None:
        if not active.history_pending:
            return
        async with active.restore_lock:
            if not active.history_pending or active.closed:
                return
            try:
                rows = await self.closed_rows(active.session.claude_session_id)
            except OSError:
                active.emit({"type": "notice", "level": "info", "text": "Could not read the saved conversation."}, touch=False)
            else:
                if active.closed:
                    return
                for event in history_events(rows, active.mapping):
                    active.emit(event, touch=False)
            active.history_pending = False
