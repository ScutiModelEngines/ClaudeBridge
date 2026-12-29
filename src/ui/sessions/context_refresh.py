"""Asks Claude Code how full the context is after a turn, and compacts it when it is due."""
from __future__ import annotations

from collections.abc import Callable
from time import time

from src.ui.context_report import parse_context
from src.ui.events import total_output, total_tokens
from src.ui.input_lines import user_line
from src.ui.insights import context_summary
from src.ui.session_policy import compact_due
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.session_saver import SessionSaver


class ContextRefresh:
    def __init__(self, saver: SessionSaver, drain: Callable[[ActiveSession], None]) -> None:
        self._saver = saver
        self._drain = drain

    async def ask(self, active: ActiveSession) -> None:
        active.refreshing_context = True
        try:
            await active.write(user_line("/context"))
        except ConnectionError:
            pass  # An exit is reported once by the reader.

    async def receive(self, active: ActiveSession, obj: dict) -> None:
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
            active.mapping.last_total_tokens = max(active.mapping.last_total_tokens or 0, total_tokens(obj))
            active.mapping.last_total_output = max(active.mapping.last_total_output, total_output(obj))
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
