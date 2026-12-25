"""Brings the sessions of the index back, stopped, when the bridge starts."""
from __future__ import annotations

import asyncio
import math
from collections import deque
from typing import TYPE_CHECKING

from src.ui.conversations.records import mark_origin
from src.ui.providers.provider_ids import PROVIDERS, RETIRED, in_use
from src.ui.sandbox.launch import project_of
from src.ui.sandbox.place import is_sandbox
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.open_sessions import OpenSessions
from src.ui.sessions.saved_conversations import SavedConversations
from src.ui.sessions.session import Session
from src.ui.sessions.session_saver import read_shared_state

if TYPE_CHECKING:
    from src.ui.store import Store


def _saved_session(entry: dict) -> Session | None:
    """The session of an index entry, or None when the entry is damaged."""
    try:
        session = Session(**{**entry, "state": "stopped"})
        if session.provider in RETIRED:
            session.provider, session.model = in_use(session.provider, session.model)
            session.auto = False  # FreeRouter does not choose its tier
        strings = (session.id, session.title, session.cwd, session.provider, session.model,
                   session.effort, session.permission_mode)
        if session.claude_session_id is not None:
            strings += (session.claude_session_id,)
        numbers = (session.created, session.last_activity, session.cost_usd)
        if (not session.id or session.provider not in PROVIDERS
                or any(not isinstance(value, str) for value in strings)
                or any(type(value) not in (int, float) or not math.isfinite(value) for value in numbers)):
            return None
        for value in strings:
            value.encode("utf-8")
    except (TypeError, UnicodeError, OverflowError):
        return None
    return session


class SessionRestorer:
    def __init__(self, store: Store, sessions: OpenSessions, conversations: SavedConversations, ring_size: int) -> None:
        self._store = store
        self._sessions = sessions
        self._conversations = conversations
        self._ring_size = ring_size

    async def restore(self) -> None:
        for entry in await self._store.sessions():
            session = _saved_session(entry)
            if session is not None and session.id not in self._sessions:
                self._sessions[session.id] = await self._reopen(session)

    async def _reopen(self, session: Session) -> ActiveSession:
        if not is_sandbox(session.cwd):  # its saved project stays until the next start asks the sandbox
            session.project = await project_of(session.cwd)
        transcript, compacted_at = await read_shared_state(session)
        active = ActiveSession(session, deque(maxlen=self._ring_size), reload_notice=True,
                               history_pending=bool(self._conversations.available and session.claude_session_id),
                               shared_transcript=transcript, compacted_at=compacted_at)
        active.show_restored_context()
        active.finished.set()
        await asyncio.to_thread(mark_origin, session.provider, session.claude_session_id)
        return active
