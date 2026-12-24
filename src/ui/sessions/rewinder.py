"""Takes a conversation back to before one of its requests."""
from __future__ import annotations

from itertools import chain

from src.ui.conversations.history_events import history_events
from src.ui.conversations.saved_rows import rewind_point, typed_text
from src.ui.events import MapState
from src.ui.sessions.active_session import REPLAY_EVENTS, ActiveSession
from src.ui.sessions.open_sessions import OpenSessions
from src.ui.sessions.saved_conversations import SavedConversations
from src.ui.sessions.session_process import SessionProcess
from src.ui.sessions.session_saver import SessionSaver
from src.ui.sessions.session_turns import SessionTurns


class Rewinder:
    def __init__(self, sessions: OpenSessions, process: SessionProcess, saver: SessionSaver,
                 conversations: SavedConversations, turns: SessionTurns) -> None:
        self._sessions = sessions
        self._process = process
        self._saver = saver
        self._conversations = conversations
        self._turns = turns

    async def rewind(self, session_id: str, message_id: str) -> str:
        """Rewind to before a request; the browser puts its text back in the message box to edit and send again."""
        active = self._sessions[session_id]
        await self._conversations.restore(active)
        async with active.operations:
            return await self._rewind_to(active, message_id)

    async def edit(self, session_id: str, message_id: str, text: str,
                   attachments: list[dict] | None = None) -> None:
        """Rewind to before a request and send an edited copy in its place, overwriting the earlier one."""
        active = self._sessions[session_id]
        await self._conversations.restore(active)
        async with active.operations:
            await self._rewind_to(active, message_id)
            self._sessions.check_open(active)
            if active.session.state != "idle":
                raise ValueError("Session is not idle")
            active.begin_turn()
            await self._turns.ask(active, text, attachments)

    async def _rewind_to(self, active: ActiveSession, message_id: str) -> str:
        """Rewind the conversation to before a request and drop it and everything after from what was shown.
        Returns the text the user typed. The caller holds active.operations."""
        self._sessions.check_open(active)
        if not active.resting:
            raise ValueError("Session is not idle")
        asked = [event for event in chain(active.history, active.ring)
                 if event["type"] == "message" and event["role"] == "user"]
        index = next((i for i, event in enumerate(asked) if event["message_id"] == message_id), None)
        if index is None:
            raise ValueError("That request is no longer in the conversation.")
        shown = asked[index]["blocks"][0]["text"]
        session = active.session
        # A slash command is saved as markup, and a first request that never got an id was never saved:
        # there is nothing in the conversation to rewind.
        if not shown.startswith("/") and session.claude_session_id:
            rows = await self._conversations.rows(session.claude_session_id)
            nth = sum(typed_text(event["blocks"][0]["text"]) == typed_text(shown) for event in asked[index:])
            _, resume_at, start = rewind_point(rows, shown, nth)
            await self._process.terminate(active)
            active.status("stopped")
            if resume_at is None:
                session.claude_session_id = None  # nothing comes before it: a new conversation
            active.resume_at = resume_at
            self._forget(active, asked[index], rows[:start])
            await self._process.restart(active)
            await self._saver.save(active)
        elif active.process is None:
            await self._process.restart(active)
        return typed_text(shown)

    @staticmethod
    def _forget(active: ActiveSession, request: dict, before: list[dict]) -> None:
        """Forget what was shown from a request on, and tell the browser."""
        def kept(event: dict) -> bool:
            return event["seq"] < request["seq"] or event["type"] not in REPLAY_EVENTS

        active.history[:] = filter(kept, active.history)
        remaining = [event for event in active.ring if kept(event)]
        active.ring.clear()
        active.ring.extend(remaining)
        # The task list goes back too: rebuild it from the rows before the request.
        active.mapping = MapState()
        history_events(before, active.mapping)
        tasks = [task.copy() for task in active.mapping.tasks.values()]
        active.mapping.todo_shown = bool(tasks)
        active.emit({"type": "rewind", "message_id": request["message_id"]})
        active.emit({"type": "todos", "items": tasks})
