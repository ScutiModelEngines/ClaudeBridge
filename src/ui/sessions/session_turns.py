"""What the user says to a session: requests, queued and steered messages, permission answers and Stop."""
from __future__ import annotations

import asyncio
from time import time
from uuid import uuid4

from src.freemodels_choices import BY_TIER
from src.ui.input_lines import control_allow, control_deny, interrupt, set_model, user_line, withdraw
from src.ui.insights import predicted_percent
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.open_sessions import OpenSessions
from src.ui.sessions.session_namer import SessionNamer
from src.ui.sessions.session_process import SessionProcess
from src.ui.sessions.session_saver import SessionSaver
from src.ui.sessions.tier_router import TierRouter


class SessionTurns:
    def __init__(self, sessions: OpenSessions, process: SessionProcess, saver: SessionSaver, namer: SessionNamer,
                 router: TierRouter) -> None:
        self._sessions = sessions
        self._process = process
        self._saver = saver
        self._namer = namer
        self._router = router

    async def send(self, session_id: str, text: str, attachments: list[dict] | None = None) -> None:
        """attachments: [{"name": ..., "block": <Anthropic content block>}]."""
        active = self._sessions[session_id]
        if not active.resting:
            raise ValueError("Session is not idle")
        if active.refreshing_context:
            async with active.operations:
                if active.refreshing_context:
                    active.queue.append({"id": str(uuid4()), "text": text, "attachments": attachments or []})
                    active.waiting()
                    return
        async with active.operations:
            self._sessions.check_open(active)
            if active.process is None and active.session.state in ("stopped", "error"):
                await self._process.restart(active)
            if active.session.state != "idle":
                raise ValueError("Session is not idle")
            active.begin_turn()
            estimate = predicted_percent(active.session.checkpoint.get("context", {}), text)
            if active.session.auto_compact and estimate >= active.session.auto_compact:
                active.emit({"type": "notice", "level": "info", "text": f"Estimated context after this prompt: {estimate}%; attachments and tool output are not included."})
            self._namer.name(active, text)
            await self.ask(active, text, attachments)

    async def ask(self, active: ActiveSession, text: str, attachments: list[dict] | None) -> None:
        """Write a request that starts a turn. The caller holds active.operations and began the turn."""
        active.metadata()
        await self._saver.save(active)
        active.status("requesting")
        active.shown(text, attachments)
        if active.session.auto and text.strip() and not text.startswith("/"):
            await self._pick_model(active, text)
        await active.write(user_line(text, [item["block"] for item in attachments or ()]))

    async def _pick_model(self, active: ActiveSession, text: str) -> None:
        session = active.session
        active.picking = asyncio.create_task(self._router.pick(session.provider, text))
        try:
            await asyncio.wait({active.picking})
            stopped = active.picking.cancelled()
            tier = None if stopped else active.picking.result()
        finally:
            active.stop_picking()
            active.picking = None
        if stopped:
            return
        if tier is None:
            tier = "sonnet"
            active.emit({"type": "notice", "level": "info", "text": "Auto got no answer from its picking model, so this request runs on Standard. "
                                                                     "Settings has the model it uses."})
        model = BY_TIER[tier] if session.provider == "freemodels" else tier
        if model != session.model:
            await active.write(set_model(model))
            session.model = model
            active.metadata()
            await self._saver.save(active)

    async def add(self, session_id: str, text: str, attachments: list[dict] | None, queue: bool) -> None:
        """A message typed in the composer. While a turn runs it goes into that turn, where Claude reads it between
        tool calls, or with `queue` waits for the turn to end. Otherwise it is sent as usual."""
        active = self._sessions[session_id]
        if active.resting:
            try:
                await self.send(session_id, text, attachments)
                return
            except ValueError:
                pass  # another message started the turn first; join it below
        async with active.operations:
            self._sessions.check_open(active)
            item = {"id": str(uuid4()), "text": text, "attachments": attachments or []}
            # A slash command inside a turn is never reported back as read, so it waits like a queued message.
            if queue or text.startswith("/"):
                active.queue.append(item)
                active.waiting()
            else:
                await self._steer(active, item)
        if active.session.state == "idle" and not active.refreshing_context:
            self.drain(active)  # the turn ended while this one was on its way

    async def unqueue(self, session_id: str, item_id: str) -> None:
        """Take back a waiting message. Fails when Claude has it, so the browser knows whether the text is still unsent."""
        active = self._sessions[session_id]
        if item_id in active.steering:
            await self._withdraw(active, item_id)
            return
        kept = [item for item in active.queue if item["id"] != item_id]
        if len(kept) == len(active.queue):
            raise ValueError("That message is no longer waiting.")
        active.queue[:] = kept
        active.waiting()

    async def _withdraw(self, active: ActiveSession, item_id: str) -> None:
        answer = active.withdrawing.get(item_id)
        if answer is None:
            answer = active.withdrawing[item_id] = asyncio.get_running_loop().create_future()
            try:
                await active.write(withdraw(item_id))
            except (ValueError, OSError):
                active.withdrawing.pop(item_id, None)
                raise
        await asyncio.wait({answer}, timeout=5)
        if not answer.done():
            raise ValueError("Claude Code did not answer, so the message was not taken back.")
        if not answer.result():
            raise ValueError("Claude has already read that message.")

    async def steer(self, session_id: str, item_id: str) -> None:
        """Move a queued message into the running turn, or make Claude read one that is already in it now."""
        active = self._sessions[session_id]
        async with active.operations:
            self._sessions.check_open(active)
            if item_id in active.steering:
                await self._read_now(active)
                return
            item = next((entry for entry in active.queue if entry["id"] == item_id), None)
            if item is None:
                raise ValueError("That message is no longer waiting.")
            if active.resting or item["text"].startswith("/"):
                raise ValueError("That message cannot steer into a running turn.")
            active.queue[:] = [entry for entry in active.queue if entry["id"] != item_id]
            await self._steer(active, item)

    async def _read_now(self, active: ActiveSession) -> None:
        """Claude Code ends the current step and starts its next turn with the messages it holds."""
        if active.followup or any(item.get("interrupting") for item in active.steering.values()):
            return  # about to be read; another interrupt would stop the turn that answers it
        await active.write(interrupt())
        for item in active.steering.values():
            item["interrupting"] = True
        for request_id in list(active.permissions):
            active.permissions.pop(request_id)
            active.emit({"type": "permission_resolved", "request_id": request_id, "behavior": "deny"})

    async def _steer(self, active: ActiveSession, item: dict) -> None:
        active.steering[item["id"]] = item  # before the write: a turn that ends meanwhile must see it
        active.waiting()
        await active.write({**user_line(item["text"], [a["block"] for a in item["attachments"]]), "uuid": item["id"]})

    def drain(self, active: ActiveSession) -> None:
        """Sends the next queued message. A task, not an await: the reader calls this and a send may wait for it."""
        if not active.queue or active.steering or (active.draining and not active.draining.done()):
            return

        async def send_next() -> None:
            if active.closed or active.session.state != "idle" or not active.queue:
                return
            item = active.queue.pop(0)
            active.waiting()
            try:
                await self.send(active.session.id, item["text"], item["attachments"])
            except (KeyError, ValueError, OSError):
                active.queue.insert(0, item)
                active.waiting()

        active.draining = asyncio.create_task(send_next())

    async def stop(self, session_id: str) -> None:
        active = self._sessions[session_id]
        active.stop_picking()
        async with active.operations:
            # Stop means stop: nothing that was waiting is sent. The browser puts the text back in the composer.
            steered = bool(active.steering)
            if active.queue or steered:
                active.queue.clear()
                active.steering.clear()
                active.waiting()
            if active.process is None or active.finished.is_set():
                return
            active.session.checkpoint.update(at=time(), outcome="interrupted")
            active.metadata()
            await self._saver.save(active)
            if steered:  # Claude Code holds those and would run them after an interrupt
                await self._process.terminate(active)
                active.status("stopped")
                await self._process.restart(active)
                return
            try:
                async with asyncio.timeout(5):
                    try:
                        await active.write(interrupt())
                    except ConnectionError:
                        pass  # The reader owns the exit status.
                    await active.finished.wait()
            except TimeoutError:
                if active.finished.is_set():
                    return
                await self._process.terminate(active)
                active.status("stopped")
                await self._process.restart(active)

    async def answer(self, session_id: str, request_id: str, behavior: str, message: str | None = None,
                     apply_suggestion: bool = False) -> None:
        active = self._sessions[session_id]
        async with active.operations:
            request = active.permissions[request_id]
            if behavior == "allow":
                line = control_allow(request_id, request["input"])
                suggestions = request["suggestions"]
                if apply_suggestion and suggestions:
                    line["response"]["response"]["updatedPermissions"] = [suggestions[0]]
            elif behavior == "deny":
                line = control_deny(request_id, message or "Denied by the user")
            else:
                raise ValueError("Unknown permission behavior")
            await active.write(line)
            active.permissions.pop(request_id, None)
            active.emit({"type": "permission_resolved", "request_id": request_id, "behavior": behavior})
            if active.session.state == "waiting_permission" and not active.permissions:
                active.status("streaming")
