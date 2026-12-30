"""Records who answered in a turn, and what the turn used once it is over."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from time import time

from src.ui.checkpoint import finish_checkpoint, task_counts
from src.ui.conversations.records import record_answer, record_turn
from src.ui.insights import failure_class
from src.ui.providers.provider_ids import ORIGIN_NAMES
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.session_saver import SessionSaver

_LOG = logging.getLogger(__name__)


class TurnRecord:
    def __init__(self, saver: SessionSaver) -> None:
        self._saver = saver

    async def answered(self, active: ActiveSession, obj: dict) -> None:
        await self._origin(active, obj)
        if not obj.get("parent_tool_use_id") and isinstance(obj.get("uuid"), str) and any(
                block.get("type") == "text" for block in obj["message"]["content"]):
            active.answer_uuid = obj["uuid"]

    @staticmethod
    async def _origin(active: ActiveSession, obj: dict) -> None:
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

    async def finish(self, active: ActiveSession, obj: dict, event: dict) -> None:
        """The turn is over: its cost, counts, closing line and checkpoint."""
        session = active.session
        session.cost_usd = round(session.cost_usd + event["last_cost_usd"], 12)
        event["cost_usd"] = session.cost_usd
        event["provider"] = session.provider
        event["model"] = event["model"] or session.model
        usage = obj.get("usage") or {}
        event["breakdown"] = {
            "source": session.claude_session_id or session.id,
            "models": event.pop("model_deltas", []) or [{
                "model": event["model"], "inputTokens": usage.get("input_tokens"),
                "outputTokens": usage.get("output_tokens"), "cacheReadInputTokens": usage.get("cache_read_input_tokens"),
                "cacheCreationInputTokens": event.get("cache_writes"),
            }],
            "usd": event["last_cost_usd"] if session.provider == "claude" and event.get("reported_cost") else None,
            "failed": bool(obj.get("is_error")),
        }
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
                key: event[key] for key in ("duration_s", "finished_at", "provider", "model", "worked", "speeds", "tokens",
                                          "tokens_output", "breakdown")})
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
