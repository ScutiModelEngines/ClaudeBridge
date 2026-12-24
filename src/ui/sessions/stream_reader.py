"""Reads what Claude Code writes on its stream and applies it to the session."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from time import time

from src.ui.child_process import kill
from src.ui.context_report import parse_context
from src.ui.conversations.records import mark_origin, record_answer, record_turn
from src.ui.events import map_line
from src.ui.input_lines import control_allow, control_deny, user_line
from src.ui.insights import context_summary, failure_class
from src.ui.project import project_context
from src.ui.providers.provider_ids import ORIGIN_NAMES
from src.ui.session_policy import checkpoint_event, compact_due, conversation_path, finish_checkpoint, task_counts
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.session_saver import SessionSaver

_LOG = logging.getLogger(__name__)


class StreamReader:
    def __init__(self, saver: SessionSaver, drain: Callable[[ActiveSession], None],
                 stop: Callable[[str], Awaitable[None]]) -> None:
        self._saver = saver
        self._drain = drain
        self._stop = stop

    async def read(self, active: ActiveSession, process: asyncio.subprocess.Process) -> None:
        stdout = process.stdout
        try:
            if stdout is not None:
                while True:
                    try:
                        line = await stdout.readline()
                    except ValueError:
                        continue  # StreamReader has discarded the oversized line or prefix.
                    if not line:
                        break
                    if active.process is not process:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(obj, dict):
                        await self.receive(active, obj)
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            kill(process)
            # Keep draining stdout so process.wait can finish even if its pipe was full.
            if stdout is not None:
                while await stdout.read(65536):
                    pass
        code = await process.wait()
        if active.process is process:
            await self._exited(active, code)

    async def _exited(self, active: ActiveSession, code: int) -> None:
        active.process = None
        active.reader = None
        # A failed context/compact command must not trap the next user prompt in the queue.
        active.refreshing_context = False
        active.compacting = False
        active.context_due = False
        active.permissions.clear()
        active.end_background()
        active.drop_steering()
        _LOG.info("session %s exit %s", active.session.id, code)
        active.status("error")
        active.emit({"type": "error", "code": code})
        active.metadata()
        await self._saver.save(active)

    async def receive(self, active: ActiveSession, obj: dict) -> None:
        kind, subtype = obj.get("type"), obj.get("subtype")
        if kind == "system" and subtype == "background_tasks_changed":
            for event in map_line(obj, active.mapping):
                active.emit(event)
            return
        if kind == "system" and subtype == "compact_boundary":
            active.compacted_at = time()
        if active.refreshing_context and not (kind == "system" and subtype == "init"):
            await self._refresh_context(active, obj)
            return
        if kind == "user" and obj.get("isReplay"):
            self._steered(active, obj)
            return
        if kind == "assistant":
            await self._answered(active, obj)
        active.mapping.now = time()
        task_notification = (obj.get("origin") or {}).get("kind") == "task-notification"
        if kind == "user" and task_notification and active.session.state == "idle":
            active.mapping.turn_started_at = active.mapping.now
            active.status("streaming")
        for event in map_line(obj, active.mapping):
            await self._apply(active, obj, event)
        if kind == "result":
            await self._turn_ended(active, task_notification)

    async def _refresh_context(self, active: ActiveSession, obj: dict) -> None:
        """The answer to /context or /compact, which the bridge sends itself after a turn."""
        if obj.get("type") == "assistant":
            text = "\n".join(block["text"] for block in obj["message"]["content"]
                             if block.get("type") == "text")
            context = parse_context(text)
            if context is not None:
                active.session.checkpoint["context"] = context_summary(context)
                active.metadata()
                await self._saver.save(active)
                active.context_due = compact_due(active.session.auto_compact, context["percent"], time(),
                                                 active.compacted_at, busy=active.compacting)
                active.emit({"type": "context", **context, "compacted_at": active.compacted_at})
        elif obj.get("type") == "result":
            total = float(obj.get("total_cost_usd") or 0)
            active.mapping.last_total_cost = max(active.mapping.last_total_cost, total)
            if active.context_due and not active.compacting and not active.mapping.background_tasks:
                active.context_due = False
                active.compacting = True
                active.emit({"type": "notice", "level": "info", "text": "Context threshold reached; compacting before the next task."})
                await active.write(user_line("/compact"))
                return
            if active.compacting:
                active.compacting = False
                active.context_due = False
                try:
                    await active.write(user_line("/context"))  # refresh usage after the summary replaces the old messages
                except ConnectionError:
                    active.refreshing_context = False
                return
            active.refreshing_context = False
            self._drain(active)

    @staticmethod
    def _steered(active: ActiveSession, obj: dict) -> None:
        """Claude Code read a message that was written into the turn."""
        item = active.steering.pop(obj.get("uuid"), None)
        if item is not None:
            active.waiting()
            active.shown(item["text"], item["attachments"], **({} if active.followup else {"steered": True}))
            active.followup = False

    async def _answered(self, active: ActiveSession, obj: dict) -> None:
        await self._record(active, obj)
        if not obj.get("parent_tool_use_id") and isinstance(obj.get("uuid"), str) and any(
                block.get("type") == "text" for block in obj["message"]["content"]):
            active.answer_uuid = obj["uuid"]

    @staticmethod
    async def _record(active: ActiveSession, obj: dict) -> None:
        """Records who gave a main-conversation answer, for router and API-provider sessions."""
        session = active.session
        name = ORIGIN_NAMES.get(session.provider)
        uuid, message = obj.get("uuid"), obj.get("message") or {}
        if (not name or not session.claude_session_id or obj.get("parent_tool_use_id") or obj.get("error")
                or obj.get("isApiErrorMessage") or message.get("model") == "<synthetic>"
                or not isinstance(uuid, str) or not re.fullmatch(r"[\w-]+", uuid)):
            return
        known_id, folder = active.records
        folder = await asyncio.to_thread(record_answer, folder if known_id == session.claude_session_id else None,
                                         session.claude_session_id, name, uuid, active.model_id or session.model)
        active.records = (session.claude_session_id, folder)

    async def _apply(self, active: ActiveSession, obj: dict, event: dict) -> None:
        event_type = event["type"]
        if checkpoint_event(active.session.checkpoint, active.edit_candidates, active.session.cwd, event, active.mapping.now):
            active.metadata()
            await self._saver.save(active)
        if event_type == "speed" and active.session.provider == "freemodels":
            return  # FreeRouter measures its own answers and names the real model (`freemodels_route`)
        if event_type == "session":
            await self._started(active, event)
            return
        if event_type == "status":
            self._status(active, obj, event)
            return
        if event_type == "permission_request":
            await self._permission(active, event)
            return
        if event_type == "tool_result":
            if event.get("is_error"):
                self._tool_failed(active, event)
        elif event_type == "usage":
            await self._usage(active, obj, event)
        elif event_type in ("text_delta", "thinking_delta", "message", "tool_use"):
            if active.session.state == "requesting":
                active.status("streaming")
            if event_type == "tool_use":
                event["started_at"] = active.mapping.now
                active.count("tool_calls")
        active.emit(event)

    async def _started(self, active: ActiveSession, event: dict) -> None:
        session = active.session
        session.claude_session_id = event["claude_session_id"]
        active.shared_transcript = await asyncio.to_thread(conversation_path, session.claude_session_id)
        # The selected project is fixed for this session; do not overwrite it from a tool or transcript.
        session.project = await asyncio.to_thread(project_context, session.cwd)
        active.model_id = event["model"] or ""  # session.model stays the tier the menu knows
        active.metadata()
        await self._saver.save(active)

    @staticmethod
    def _status(active: ActiveSession, obj: dict, event: dict) -> None:
        if obj.get("type") == "result" and active.steering:  # the next turn starts at once, with those messages
            active.reset_tasks()
            active.followup = True
            active.mapping.turn_started_at = active.mapping.now
            active.status("requesting", force=True)
            return
        active.permissions.clear()
        active.status(event["state"], force=True)

    @staticmethod
    async def _permission(active: ActiveSession, event: dict) -> None:
        if active.session.permission_mode == "bypassPermissions":
            reply = (control_deny(event["request_id"],
                                  "AskUserQuestion is unavailable while bypass permissions are active. Continue without asking the user.")
                     if event["name"] == "AskUserQuestion"
                     else control_allow(event["request_id"], event["input"]))
            await active.write(reply)
            return
        active.permissions[event["request_id"]] = event
        active.emit(event)  # before the status, so a client that sees the state finds the request
        active.status("waiting_permission")

    def _tool_failed(self, active: ActiveSession, event: dict) -> None:
        active.count("errors_" + active.session.checkpoint["last_error_class"])
        active.count("tool_errors")
        content = str(event.get("content", ""))
        if "ClaudeBridge loop circuit open" in content and not active.loop_interrupt:
            active.loop_interrupt = True
            active.count("loop_stops")
            why = re.search(r"loop circuit open \(([^)]*)\)", content)
            active.emit({"type": "notice", "level": "info", "text": "Tool loop stopped"
                         + (": " + why.group(1) if why else "") + ". Send a new instruction to continue."})
            asyncio.create_task(self._stop(active.session.id))
        elif "already ran 3 times" in content:
            active.count("duplicate_blocks")

    async def _usage(self, active: ActiveSession, obj: dict, event: dict) -> None:
        """The turn is over: its cost, counts, closing line and checkpoint."""
        session = active.session
        session.cost_usd = round(session.cost_usd + event["last_cost_usd"], 12)
        event["cost_usd"] = session.cost_usd
        event["provider"] = session.provider
        event["model"] = event["model"] or session.model
        if obj.get("is_error"):
            category = failure_class(obj.get("errors") or obj.get("result") or "")
            session.checkpoint["last_error_class"] = category
            active.count("turn_errors_" + category)
        counts = {**active.turn_metrics, "turns": 1, "input_tokens": event["input_tokens"],
                  "output_tokens": event["output_tokens"], "cached_tokens": event.get("cached_tokens", 0),
                  "duration_s": event["duration_s"],
                  "failed_turns": int(bool(obj.get("is_error")))}
        for key, value in counts.items():
            session.metrics[key] = session.metrics.get(key, 0) + value
        active.turn_metrics = {}  # a steered or background follow-up has its own counts
        event["worked"], active.worked = active.worked, []
        if active.answer_uuid and session.claude_session_id:
            await asyncio.to_thread(record_turn, session.claude_session_id, active.answer_uuid, {
                key: event[key] for key in ("duration_s", "finished_at", "provider", "model", "worked", "speeds")})
        active.answer_uuid = None
        _LOG.info("turn_metrics %s", json.dumps({"session_id": session.id, "provider": session.provider,
                                                 "model": event["model"], **counts}, ensure_ascii=True))
        session.checkpoint["task_counts"] = task_counts(active.mapping.tasks.values())
        finish_checkpoint(session.checkpoint, time(),
                          "interrupted" if active.loop_interrupt or session.checkpoint.get("outcome") == "interrupted"
                          else "error" if obj.get("is_error") else "finished",
                          session.claude_session_id)
        active.metadata()
        await self._saver.save(active)

    async def _turn_ended(self, active: ActiveSession, task_notification: bool) -> None:
        asyncio.create_task(asyncio.to_thread(mark_origin, active.session.provider, active.session.claude_session_id))
        if active.steering or active.loop_interrupt:
            return
        if active.mapping.background_tasks or task_notification:
            self._drain(active)
            return
        active.refreshing_context = True
        try:
            await active.write(user_line("/context"))
        except ConnectionError:
            pass  # An exit is reported once by the reader.
