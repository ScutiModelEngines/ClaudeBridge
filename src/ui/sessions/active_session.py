"""One open session: its process, the turn it is in and the events the browser gets."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from time import time

from src.ui.conversations.saved_rows import with_attachment_note
from src.ui.events import MapState
from src.ui.session_policy import begin_checkpoint
from src.ui.sessions.session import Session
from src.ui.speed import add_answer

_LOG = logging.getLogger(__name__)
REPLAY_EVENTS = {"waiting", "message", "tool_use", "tool_result", "media", "todos", "usage", "background", "context"}


@dataclass
class ActiveSession:
    session: Session
    ring: deque[dict]
    history: list[dict] = field(default_factory=list)
    process: asyncio.subprocess.Process | None = None
    reader: asyncio.Task[None] | None = None
    mapping: MapState = field(default_factory=MapState)
    model_id: str = ""  # what the CLI runs for the session's tier
    operations: asyncio.Lock = field(default_factory=asyncio.Lock)
    restore_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    writer: asyncio.Lock = field(default_factory=asyncio.Lock)
    persistence: asyncio.Lock = field(default_factory=asyncio.Lock)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: set[asyncio.Queue[dict | None]] = field(default_factory=set)
    permissions: dict[str, dict] = field(default_factory=dict)
    refreshing_context: bool = False
    compacted_at: float | None = None
    context_due: bool = False
    compacting: bool = False
    loop_interrupt: bool = False
    turn_metrics: dict = field(default_factory=dict)
    worked: list[dict] = field(default_factory=list)  # FreeRouter: sources and models that answered this turn, first answer first
    answer_uuid: str | None = None  # transcript row of this turn's last text answer
    edit_candidates: dict = field(default_factory=dict)
    shared_transcript: Path | None = None
    seq: int = 0
    closed: bool = False
    reload_notice: bool = False
    fork: bool = False  # the first start copies the resumed conversation instead of continuing it
    fork_of: str | None = None  # until the copy has its own id, the session still carries this one
    history_pending: bool = False
    auto_title: bool = False  # the name is cut from a request; a model or the user may still give a better one
    title_source: str = ""
    title_tries: int = 0
    naming: asyncio.Task[None] | None = None
    picking: asyncio.Task[str] | None = None  # the tier of this request, while `auto` asks for it
    resume_at: str | None = None  # the next start drops the conversation after this answer
    records: tuple[str, Path | None] = ("", None)  # claude session id and its ccb-providers folder
    queue: list[dict] = field(default_factory=list)
    steering: dict[str, dict] = field(default_factory=dict)  # written into the turn, not yet read by Claude Code
    followup: bool = False  # the turn ended first: what is left in `steering` starts a turn of its own
    draining: asyncio.Task[None] | None = None

    @property
    def resting(self) -> bool:
        return self.session.state in ("idle", "stopped", "error")

    def stop_picking(self) -> None:
        """The request goes on with the tier the session has."""
        if self.picking is not None:
            self.picking.cancel()

    def reset_tasks(self) -> None:
        """A new request starts its own checklist; earlier tasks stay only in Claude Code."""
        event = self.mapping.reset_tasks()
        if event is not None:
            self.emit(event)

    def begin_turn(self) -> None:
        self.reset_tasks()
        self.mapping.turn_started_at = time()
        self.turn_metrics = {}
        self.loop_interrupt = False
        begin_checkpoint(self.session.checkpoint, time())

    def count(self, name: str) -> None:
        self.turn_metrics[name] = self.turn_metrics.get(name, 0) + 1

    def end_background(self) -> None:
        if self.mapping.background_tasks:
            self.mapping.background_tasks = 0
            self.emit({"type": "background", "count": 0})

    def show_restored_context(self) -> None:
        context = self.session.checkpoint.get("context")
        if isinstance(context, dict) and context.get("window"):
            self.emit({"type": "context", **context, "compacted_at": self.compacted_at}, touch=False)

    def answered(self, source: str, model: str, rate: object) -> None:
        add_answer(self.worked, source, model, rate)
        if isinstance(rate, (int, float)) and rate > 0:
            self.emit({"type": "speed", "model": model, "tokens_per_s": rate}, touch=False)

    def waiting(self) -> None:
        """Tells the browser which messages have not reached Claude yet."""
        self.emit({"type": "waiting", "items": [
            {"id": key, "text": item["text"], "mode": mode}
            for mode, items in (("steer", self.steering.items()), ("queue", ((i["id"], i) for i in self.queue)))
            for key, item in items]}, touch=False)

    def drop_steering(self) -> None:
        """The process that held these messages is gone."""
        self.followup = False
        if self.steering:
            self.steering.clear()
            self.waiting()

    def shown(self, text: str, attachments: list[dict] | None, **extra) -> None:
        """Claude Code does not echo a typed turn as a message, so the event stream carries it (replay after a reload)."""
        blocks = [{"type": "text", "text": with_attachment_note(text, [item["name"] for item in attachments or ()])}]
        for item in attachments or ():
            block = item.get("block") or {}
            if block.get("type") == "image":
                source = block.get("source")
                source = source if isinstance(source, dict) else {}
                blocks.append({"type": "attachment", "name": item["name"],
                               "media_type": source.get("media_type", "image/png"), "data": source.get("data", "")})
            elif block.get("type") == "text":
                raw = str(block.get("text", ""))
                prefix = f"File {item['name']}:\n```\n"
                body = raw[len(prefix):-4] if raw.startswith(prefix) and raw.endswith("\n```") else raw
                blocks.append({"type": "attachment", "name": item["name"], "media_type": "text/plain", "text": body})
        self.emit({"type": "message", "message_id": f"user-{self.seq + 1}", "role": "user",
                   "blocks": blocks, "sent_at": time(), **extra})

    def emit(self, event: dict, *, touch: bool = True) -> None:
        self.seq += 1
        if touch:
            self.session.last_activity = time()
        event = {**event, "session_id": self.session.id, "seq": self.seq}
        if self.ring and len(self.ring) == self.ring.maxlen and self.ring[0]["type"] in REPLAY_EVENTS:
            self.history.append(self.ring[0])
        self.ring.append(event)
        for subscriber in self.subscribers:
            subscriber.put_nowait(event)

    def status(self, state: str, *, force: bool = False) -> None:
        if self.session.state == state and not force:
            return
        if self.resting:
            self.worked, self.answer_uuid = [], None
        self.session.state = state
        if state in ("stopped", "error") and self.session.checkpoint.get("outcome") == "in_progress":
            self.session.checkpoint.update(at=time(), outcome="interrupted")
        if state in ("idle", "stopped", "error"):
            self.finished.set()
        else:
            self.finished.clear()
        _LOG.info("session %s state %s", self.session.id, state)
        self.emit({"type": "status", "state": state,
                   "started_at": None if self.finished.is_set() else self.mapping.turn_started_at})

    def metadata(self) -> None:
        session = self.session
        self.emit({"type": "session", "title": session.title, "cwd": session.cwd,
                   "provider": session.provider, "model": session.model, "effort": session.effort,
                   "permission_mode": session.permission_mode, "claude_session_id": session.claude_session_id,
                   "auto": session.auto, "auto_compact": session.auto_compact, "project": session.project,
                   "metrics": dict(session.metrics), "checkpoint": dict(session.checkpoint)})

    async def write(self, line: dict) -> None:
        async with self.writer:
            process = self.process
            if process is None or process.stdin is None:
                raise ValueError("Session process is unavailable")
            process.stdin.write(json.dumps(line).encode("utf-8") + b"\n")
            await process.stdin.drain()
