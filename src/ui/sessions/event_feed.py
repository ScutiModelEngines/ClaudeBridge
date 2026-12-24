"""Streams the events of a session to a browser, from the event it saw last."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from itertools import chain

from src.ui.sessions.open_sessions import OpenSessions
from src.ui.sessions.saved_conversations import SavedConversations


class EventFeed:
    def __init__(self, sessions: OpenSessions, conversations: SavedConversations) -> None:
        self._sessions = sessions
        self._conversations = conversations

    def subscribe(self, session_id: str, last_seq: int | None) -> AsyncIterator[dict]:
        active = self._sessions[session_id]

        async def events() -> AsyncIterator[dict]:
            await self._conversations.restore(active)
            queue: asyncio.Queue[dict | None] = asyncio.Queue()
            cursor = 0 if last_seq is None else last_seq
            notice = None
            # No await between the replay snapshot and subscribing to new events.
            if not active.closed and active.reload_notice:
                if cursor > active.seq:
                    cursor = 0  # The previous server's cursor can outlive its ring.
                active.reload_notice = False
                active.seq += 1
                notice = {"type": "notice", "level": "info", "session_id": active.session.id, "seq": active.seq,
                          "text": "Resumed session."}
            replay = [event for event in chain(active.history, active.ring) if event["seq"] > cursor]
            if not active.closed:
                active.subscribers.add(queue)
            else:
                queue.put_nowait(None)
            try:
                for event in replay:
                    yield event
                if notice is not None:
                    yield notice
                while (event := await queue.get()) is not None:
                    if event["seq"] > cursor:
                        yield event
            finally:
                active.subscribers.discard(queue)

        return events()
