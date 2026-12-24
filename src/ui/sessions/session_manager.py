"""Opens, changes and closes the web sessions, and streams their events."""
from __future__ import annotations

import asyncio
import math
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import asdict, replace
from itertools import chain
from pathlib import Path
from time import time
from typing import TYPE_CHECKING
from uuid import uuid4

from src.ui.child_process import Launcher, launch_claude
from src.ui.conversations.history_events import history_events
from src.ui.conversations.records import mark_origin
from src.ui.project import project_context
from src.ui.providers.provider_environment import provider_environment
from src.ui.providers.provider_ids import FREEMODELS_MODELS, PROVIDERS
from src.ui.session_policy import move_conversation
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.open_sessions import OpenSessions
from src.ui.sessions.rewinder import Rewinder
from src.ui.sessions.saved_conversations import ReadHistory, SavedConversations
from src.ui.sessions.session import Session
from src.ui.sessions.session_namer import SessionNamer
from src.ui.sessions.session_process import SessionProcess
from src.ui.sessions.session_saver import SessionSaver, read_shared_state
from src.ui.sessions.session_turns import SessionTurns
from src.ui.sessions.stream_reader import StreamReader
from src.ui.sessions.tier_router import TierRouter
from src.ui.titles import TitleWriter

if TYPE_CHECKING:
    from src.ui.store import Store

_PROCESS_FIELDS = {"provider", "model", "effort", "permission_mode", "cwd"}


class SessionManager:
    def __init__(self, store: Store, launcher: Launcher | None = None, ring_size: int = 2000,
                 history: ReadHistory | None = None, write_titles: bool = False) -> None:
        launcher = launcher or launch_claude
        self._store = store
        self._ring_size = ring_size
        self._sessions = OpenSessions()
        self._lifecycle = asyncio.Lock()
        self._saver = SessionSaver(store)
        self.conversations = SavedConversations(history)
        self._reader = StreamReader(self._saver, drain=lambda active: self.turns.drain(active),
                                    stop=lambda session_id: self.turns.stop(session_id))
        self._process = SessionProcess(launcher, provider_environment, self.conversations, self._reader)
        self._namer = SessionNamer(TitleWriter(provider_environment, launcher) if write_titles else None, self.update)
        self.turns = SessionTurns(self._sessions, self._process, self._saver, self._namer,
                                  TierRouter(provider_environment, launcher))
        self.rewinder = Rewinder(self._sessions, self._process, self._saver, self.conversations, self.turns)

    async def load(self) -> None:
        async with self._lifecycle:
            if self._sessions.shutting_down:
                return
            for entry in await self._store.sessions():
                try:
                    session = Session(**{**entry, "state": "stopped"})
                    strings = (session.id, session.title, session.cwd, session.provider, session.model,
                               session.effort, session.permission_mode)
                    if session.claude_session_id is not None:
                        strings += (session.claude_session_id,)
                    numbers = (session.created, session.last_activity, session.cost_usd)
                    if (not session.id or session.provider not in PROVIDERS
                            or any(not isinstance(value, str) for value in strings)
                            or any(type(value) not in (int, float) or not math.isfinite(value) for value in numbers)):
                        continue
                    for value in strings:
                        value.encode("utf-8")
                except (TypeError, UnicodeError, OverflowError):
                    continue
                if session.id not in self._sessions:
                    session.project = await asyncio.to_thread(project_context, session.cwd)
                    transcript, compacted_at = await read_shared_state(session)
                    active = ActiveSession(session, deque(maxlen=self._ring_size), reload_notice=True,
                                           history_pending=bool(self.conversations.available and session.claude_session_id),
                                           shared_transcript=transcript, compacted_at=compacted_at)
                    active.show_restored_context()
                    active.finished.set()
                    await asyncio.to_thread(mark_origin, session.provider, session.claude_session_id)
                    self._sessions[session.id] = active

    async def create(self, cwd, provider, model, effort, permission_mode, resume: str | None = None,
                     history: list[dict] | None = None, fork: bool = False, title: str | None = None,
                     auto_title: bool = False) -> Session:
        if provider not in PROVIDERS:
            raise ValueError("Unknown provider")
        if provider == "freemodels" and model not in FREEMODELS_MODELS:
            raise ValueError("Unknown FreeRouter tier")
        cwd = str(Path(cwd).resolve())
        now = time()
        session = Session(uuid4().hex, title or Path(cwd).name or cwd, cwd, provider, model, effort,
                          permission_mode, "idle", now, now, 0.0, resume)
        transcript, compacted_at = await read_shared_state(session) if resume and not fork else (None, None)
        active = ActiveSession(session, deque(maxlen=self._ring_size), fork=fork and resume is not None,
                               fork_of=resume if fork else None,
                               shared_transcript=transcript, compacted_at=compacted_at)
        active.show_restored_context()
        async with self._lifecycle:
            if self._sessions.shutting_down:
                raise ValueError("Session manager is shutting down")
            try:
                past = history_events(history or [], active.mapping)
                await self._process.start(active)
                for event in past:
                    active.emit(event)
                await self._saver.save(active)
            except BaseException:
                await self._process.terminate(active)
                raise
            self._sessions[session.id] = active
        if auto_title:
            active.auto_title = True
            active.title_source = next((event["blocks"][0].get("text") or "" for event in past
                                        if event["type"] == "message" and event.get("role") == "user" and event.get("blocks")), "")
            self._namer.write_title(active)
        return session

    def list(self) -> list[Session]:
        return [active.session for active in self._sessions.values()]

    def get(self, session_id: str) -> Session | None:
        active = self._sessions.get(session_id)
        return active.session if active is not None else None

    def asking(self, session_id: str) -> bool:
        """Whether a session waits on a question to the user, not on a permission."""
        active = self._sessions.get(session_id)
        return active is not None and any(event.get("name") == "AskUserQuestion" for event in active.permissions.values())

    def pending_permissions(self, session_id: str) -> list[dict]:
        active = self._sessions.get(session_id)
        return [dict(request) for request in active.permissions.values()] if active else []

    def background_tasks(self, session_id: str) -> int:
        return self._sessions[session_id].mapping.background_tasks

    def freemodels_route(self, claude_session_id: str, info: dict) -> None:
        """FreeRouter picked a source and model for this Claude conversation: show it on its web session."""
        for active in self._sessions.values():
            if active.session.claude_session_id == claude_session_id and active.session.provider == "freemodels":
                source, model = info.get("source"), info.get("model")
                if not info.get("answered"):
                    active.emit({"type": "route", "source": source, "model": model}, touch=False)
                elif source and model:
                    active.answered(source, model, info.get("tokens_per_s"))  # goes out with the turn's usage event

    def notify(self, session_id: str, text: str) -> None:
        """Show a notice at the top of a session."""
        self._sessions[session_id].emit({"type": "notice", "level": "info", "text": text})

    async def update(self, session_id: str, **fields) -> Session:
        if fields.keys() - (_PROCESS_FIELDS | {"title", "auto", "auto_compact"}):
            raise ValueError("Unknown session field")
        active = self._sessions[session_id]
        async with active.operations:
            if active.closed:
                raise KeyError(session_id)
            session = active.session
            restart = active.process is not None and any(
                getattr(session, name) != fields[name] for name in fields.keys() & _PROCESS_FIELDS
            )
            if restart and not active.finished.is_set():
                raise ValueError("Session is busy")
            if restart:
                await self._process.terminate(active)
                active.status("stopped")
            if "cwd" in fields and fields["cwd"] != session.cwd:
                await asyncio.to_thread(move_conversation, session.claude_session_id, fields["cwd"])
            async with active.persistence:
                updated = replace(session, **fields)
                if restart:
                    updated.state = "idle"
                await self._store.save_session(asdict(updated))
                for name, value in fields.items():
                    setattr(session, name, value)
                if "title" in fields:
                    active.auto_title = False
            active.metadata()
            if restart:
                try:
                    await self._process.restart(active)
                except Exception:
                    await self._saver.save(active)
                    raise
            return session

    async def close(self, session_id: str) -> None:
        await self._close(self._sessions[session_id], remove=True)

    async def _close(self, active: ActiveSession, *, remove: bool) -> None:
        active.stop_picking()
        async with active.operations:
            if active.closed:
                return
            if active.naming is not None:
                active.naming.cancel()
            await self._process.terminate(active)
            active.status("stopped")
            await self._namer.keep(active)
            if remove:
                async with active.persistence:
                    await self._store.remove_session(active.session.id)
            active.closed = True
            del self._sessions[active.session.id]
            for subscriber in active.subscribers:
                subscriber.put_nowait(None)
            if not remove:
                await self._saver.save(active)

    def subscribe(self, session_id: str, last_seq: int | None) -> AsyncIterator[dict]:
        active = self._sessions[session_id]

        async def events() -> AsyncIterator[dict]:
            await self.conversations.restore(active)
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

    async def shutdown(self) -> None:
        async with self._lifecycle:
            self._sessions.shutting_down = True
            await asyncio.gather(*(self._close(active, remove=False) for active in self._sessions.values()))
