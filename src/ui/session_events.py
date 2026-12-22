"""Stream-json event handling for web sessions (mixed into SessionManager)."""
from __future__ import annotations

import asyncio
import json
import logging
import re

from src.ui.events import control_allow, control_deny, history_events, map_line, parse_context, user_line
from src.ui.insights import context_summary, failure_class
from src.ui.project import project_context
from src.ui.session_policy import (checkpoint_event, compact_due, conversation_path, finish_checkpoint, task_counts)
from src.ui.session_support import _ORIGIN_NAMES, _ActiveSession, _kill, mark_origin, record_answer, record_turn

_LOG = logging.getLogger("src.ui.runner")


class SessionEventsMixin:
    async def _restore_history(self, active: _ActiveSession) -> None:
        if not active.history_pending:
            return
        async with active.restore_lock:
            if not active.history_pending or active.closed:
                return
            try:
                rows = await self.past_rows(active.session.claude_session_id)
            except OSError:
                active.emit({"type": "notice", "level": "info", "text": "Could not read the saved conversation."}, touch=False)
            else:
                if active.closed:
                    return
                for event in history_events(rows, active.mapping):
                    active.emit(event, touch=False)
            active.history_pending = False

    async def _read(self, active: _ActiveSession, process: asyncio.subprocess.Process) -> None:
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
                        await self._receive(active, obj)
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            _kill(process)
            # Keep draining stdout so process.wait can finish even if its pipe was full.
            if stdout is not None:
                while await stdout.read(65536):
                    pass
        code = await process.wait()
        if active.process is process:
            active.process = None
            active.reader = None
            # A failed context/compact command must not trap the next user prompt in the queue.
            active.refreshing_context = False
            active.compacting = False
            active.context_due = False
            active.permissions.clear()
            if active.mapping.background_tasks:
                active.mapping.background_tasks = 0
                active.emit({"type": "background", "count": 0})
            active.drop_steering()
            _LOG.info("session %s exit %s", active.session.id, code)
            active.status("error")
            active.emit({"type": "error", "code": code})
            active.metadata()
            await self._save(active)

    async def _record(self, active: _ActiveSession, obj: dict) -> None:
        """Records who gave a main-conversation answer, for router and API-provider sessions."""
        session = active.session
        name = _ORIGIN_NAMES.get(session.provider)
        uuid, message = obj.get("uuid"), obj.get("message") or {}
        if (not name or not session.claude_session_id or obj.get("parent_tool_use_id") or obj.get("error")
                or obj.get("isApiErrorMessage") or message.get("model") == "<synthetic>"
                or not isinstance(uuid, str) or not re.fullmatch(r"[\w-]+", uuid)):
            return
        known_id, folder = active.records
        folder = await asyncio.to_thread(record_answer, folder if known_id == session.claude_session_id else None,
                                         session.claude_session_id, name, uuid, active.model_id or session.model)
        active.records = (session.claude_session_id, folder)

    async def _receive(self, active: _ActiveSession, obj: dict) -> None:
        kind, subtype = obj.get("type"), obj.get("subtype")
        if kind == "system" and subtype == "background_tasks_changed":
            for event in map_line(obj, active.mapping):
                active.emit(event)
            return
        if kind == "system" and subtype == "compact_boundary":
            active.compacted_at = self._now()
        if active.refreshing_context and not (kind == "system" and subtype == "init"):
            if kind == "assistant":
                text = "\n".join(block["text"] for block in obj["message"]["content"]
                                 if block.get("type") == "text")
                context = parse_context(text)
                if context is not None:
                    active.session.checkpoint["context"] = context_summary(context)
                    active.metadata()
                    await self._save(active)
                    threshold = active.session.auto_compact
                    active.context_due = compact_due(threshold, context["percent"], self._now(), active.compacted_at, busy=active.compacting)
                    active.emit({"type": "context", **context, "compacted_at": active.compacted_at})
            elif kind == "result":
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
            return

        if kind == "user" and obj.get("isReplay"):
            item = active.steering.pop(obj.get("uuid"), None)
            if item is not None:
                active.waiting()
                active.shown(item["text"], item["attachments"], **({} if active.followup else {"steered": True}))
                active.followup = False
            return
        if kind == "assistant":
            await self._record(active, obj)
            if not obj.get("parent_tool_use_id") and isinstance(obj.get("uuid"), str) and any(
                    block.get("type") == "text" for block in obj["message"]["content"]):
                active.answer_uuid = obj["uuid"]
        active.mapping.now = self._now()
        task_notification = (obj.get("origin") or {}).get("kind") == "task-notification"
        if kind == "user" and task_notification and active.session.state == "idle":
            active.mapping.turn_started_at = active.mapping.now
            active.status("streaming")
        for event in map_line(obj, active.mapping):
            event_type = event["type"]
            if checkpoint_event(active.session.checkpoint, active.edit_candidates, active.session.cwd, event, active.mapping.now):
                active.metadata()
                await self._save(active)
            if event_type == "speed" and active.session.provider == "freemodels":
                continue  # FreeRouter measures its own answers and names the real model (`freemodels_route`)
            if event_type == "session":
                session = active.session
                session.claude_session_id = event["claude_session_id"]
                active.shared_transcript = await asyncio.to_thread(conversation_path, session.claude_session_id)
                # The selected project is fixed for this session; do not overwrite it from a tool or transcript.
                session.project = await asyncio.to_thread(project_context, session.cwd)
                active.model_id = event["model"] or ""  # session.model stays the tier the menu knows
                active.metadata()
                await self._save(active)
                continue
            if event_type == "status":
                if kind == "result" and active.steering:  # the next turn starts at once, with those messages
                    self._reset_tasks(active)
                    active.followup = True
                    active.mapping.turn_started_at = active.mapping.now
                    active.status("requesting", force=True)
                    continue
                active.permissions.clear()
                active.status(event["state"], force=True)
                continue
            if event_type == "permission_request":
                if active.session.permission_mode == "bypassPermissions":
                    reply = (control_deny(event["request_id"],
                                          "AskUserQuestion is unavailable while bypass permissions are active. Continue without asking the user.")
                             if event["name"] == "AskUserQuestion"
                             else control_allow(event["request_id"], event["input"]))
                    await active.write(reply)
                    continue
                active.permissions[event["request_id"]] = event
                active.emit(event)  # before the status, so a client that sees the state finds the request
                active.status("waiting_permission")
                continue
            elif event_type == "tool_result":
                metric = active.turn_metrics
                if event.get("is_error"):
                    category = active.session.checkpoint["last_error_class"]
                    key = "errors_" + category
                    metric[key] = metric.get(key, 0) + 1
                    metric["tool_errors"] = metric.get("tool_errors", 0) + 1
                    content = str(event.get("content", ""))
                    if "ClaudeBridge loop circuit open" in content and not active.loop_interrupt:
                        active.loop_interrupt = True
                        metric["loop_stops"] = metric.get("loop_stops", 0) + 1
                        why = re.search(r"loop circuit open \(([^)]*)\)", content)
                        active.emit({"type": "notice", "level": "info", "text": "Tool loop stopped"
                                     + (": " + why.group(1) if why else "") + ". Send a new instruction to continue."})
                        asyncio.create_task(self.stop(active.session.id))
                    elif "already ran 3 times" in content:
                        metric["duplicate_blocks"] = metric.get("duplicate_blocks", 0) + 1
            elif event_type == "usage":
                active.session.cost_usd = round(active.session.cost_usd + event["last_cost_usd"], 12)
                event["cost_usd"] = active.session.cost_usd
                event["provider"] = active.session.provider
                event["model"] = event["model"] or active.session.model
                metrics = active.session.metrics
                if obj.get("is_error"):
                    category = failure_class(obj.get("errors") or obj.get("result") or "")
                    active.session.checkpoint["last_error_class"] = category
                    key = "turn_errors_" + category
                    active.turn_metrics[key] = active.turn_metrics.get(key, 0) + 1
                counts = {**active.turn_metrics, "turns": 1, "input_tokens": event["input_tokens"],
                          "output_tokens": event["output_tokens"], "cached_tokens": event.get("cached_tokens", 0),
                          "duration_s": event["duration_s"],
                          "failed_turns": int(bool(obj.get("is_error")))}
                for key, value in counts.items():
                    metrics[key] = metrics.get(key, 0) + value
                active.turn_metrics = {}  # a steered or background follow-up has its own counts
                event["worked"], active.worked = active.worked, []
                if active.answer_uuid and active.session.claude_session_id:
                    await asyncio.to_thread(record_turn, active.session.claude_session_id, active.answer_uuid, {
                        key: event[key] for key in ("duration_s", "finished_at", "provider", "model", "worked", "speeds")})
                active.answer_uuid = None
                _LOG.info("turn_metrics %s", json.dumps({"session_id": active.session.id,
                    "provider": active.session.provider, "model": event["model"], **counts},
                    ensure_ascii=True))
                active.session.checkpoint["task_counts"] = task_counts(active.mapping.tasks.values())
                finish_checkpoint(active.session.checkpoint, self._now(),
                                  "interrupted" if active.loop_interrupt or active.session.checkpoint.get("outcome") == "interrupted"
                                  else "error" if obj.get("is_error") else "finished",
                                  active.session.claude_session_id)
                active.metadata()
                await self._save(active)
            elif event_type in ("text_delta", "thinking_delta", "message", "tool_use"):
                if active.session.state == "requesting":
                    active.status("streaming")
                if event_type == "tool_use":
                    event["started_at"] = active.mapping.now
                    active.turn_metrics["tool_calls"] = active.turn_metrics.get("tool_calls", 0) + 1
            active.emit(event)
        if kind == "result":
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
