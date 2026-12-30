"""Session handoff (feature 16) and smart recovery (feature 19).

One continuation guard serves both: a handoff sends confirmed text to a new linked session, and a recovery
resumes an interrupted turn from its checkpoint. Both must be built from data the bridge already has — the
saved checkpoint of a session and the visible turns of its conversation — so this module reads no hidden
reasoning, tool payloads or credentials, and launches nothing on its own without an explicit confirmation.

The route object is built by `continuation_routes(manager)` and put together in `src/ui/api.py`.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.request_fields import folder_field, json_body, text_field
from src.ui.routes.manager_calls import manager_call, session_of

if TYPE_CHECKING:
    from src.ui.sessions.session import Session
    from src.ui.sessions.session_manager import SessionManager

# The sections a handoff may carry, in the order the dialog shows them. Each is filled from visible records
# only; a section the user leaves out is dropped before the text is previewed and sent.
HANDOFF_SECTIONS = ("goal", "decisions", "completed", "changed_paths", "failed_checks", "next_action")
# One confirmation makes at most one destination. A second confirmation with the same operation ID returns
# the first result instead of launching again.
_OPERATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_MAX_TEXT = 200_000
_HANDOFF_FIELDS = {"operation_id", "text", "sections", "provider", "model", "effort", "cwd", "title", "permission_mode", "revision"}
_RECOVERY_FIELDS = {"operation_id", "text", "action", "provider", "model", "effort", "cwd", "title", "revision"}


class ContinuationRoutes:
    """Handoff drafts, confirmed continuations and checkpoint recovery."""

    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager
        # A continuation reference is source turn + checkpoint revision + unique operation ID. This guard
        # reserves the operation atomically so a repeated confirmation yields one destination.
        self._operations: dict[str, str] = {}
        self._lock = asyncio.Lock()

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/sessions/{id}/handoff", self.handoff),
            Route("/sessions/{id}/handoff", self.launch_handoff, methods=["POST"]),
            Route("/sessions/{id}/recovery", self.recovery),
            Route("/sessions/{id}/recovery", self.act_on_recovery, methods=["POST"]),
        ]

    async def handoff(self, request: Request) -> Response:
        """The editable handoff of a paused or finished turn, built locally from visible records."""
        session = session_of(self._manager, request)
        draft = await asyncio.to_thread(self._draft, session)
        return JSONResponse(draft)

    async def launch_handoff(self, request: Request) -> Response:
        """Confirm before sending: launch a new linked session with only the confirmed text and destination."""
        source = session_of(self._manager, request)
        body = await json_body(request, _HANDOFF_FIELDS)
        operation_id = self._operation_id(body.get("operation_id"))
        text = self._confirmed_text(body.get("text"))
        self._check_revision(body.get("revision"), source)
        destination = await self._destination(body, source)
        return await self._launch(operation_id, source, destination, text, title=self._title(body, source))

    async def recovery(self, request: Request) -> Response:
        """Reconcile the checkpoint with live state: what is uncertain, and whether inspection is required."""
        session = session_of(self._manager, request)
        return JSONResponse(await asyncio.to_thread(self._recovery_state, session))

    async def act_on_recovery(self, request: Request) -> Response:
        """Inspect, edit continuation, hand off or dismiss. A continuation reuses the handoff guard."""
        session = session_of(self._manager, request)
        body = await json_body(request, _RECOVERY_FIELDS)
        action = text_field("action", body.get("action"))
        if action not in ("inspect", "dismiss", "handoff", "continue"):
            raise BridgeError(400, "Unsupported recovery action.")
        if action in ("inspect", "dismiss"):
            # Read-only or a note that the user dealt with it; no session is launched and no state changes.
            return JSONResponse({"action": action, "session_id": session.id, "launched": None})
        operation_id = self._operation_id(body.get("operation_id"))
        text = self._confirmed_text(body.get("text"))
        self._check_revision(body.get("revision"), session)
        destination = await self._destination(body, session)
        recovery = self._recovery_state(session)
        if not recovery["recoverable"] or recovery["needs_inspection"]:
            raise BridgeError(409, "This session is no longer interrupted.")
        result = await self._launch(f"recovery:{session.id}:{body.get('revision')}", session, destination, text,
                                    title=self._title(body, session))
        return JSONResponse({"session_id": session.id, "action": action, "launched": json.loads(result.body)})

    # -- the continuation guard -------------------------------------------------

    def _operation_id(self, value: object) -> str:
        if not isinstance(value, str) or not _OPERATION.fullmatch(value):
            raise BridgeError(400, "operation_id must be a short identifier.")
        return value

    def _check_revision(self, value: object, session: Session) -> None:
        """The checkpoint may have moved since the draft was shown: recheck it before launching."""
        current = session.checkpoint.get("at")
        if value != current or session.state in ("requesting", "streaming", "waiting_permission"):
            raise BridgeError(409, "The session changed since this draft was prepared. Refresh and try again.")

    def _confirmed_text(self, value: object) -> str:
        text = text_field("text", value)
        if not text.strip():
            raise BridgeError(400, "Enter the text to send.")
        if len(text) > _MAX_TEXT:
            raise BridgeError(400, "The continuation text is too long.")
        return text

    def _title(self, body: dict, source: Session) -> str:
        title = body.get("title")
        if title is None:
            return f"Handoff of {source.title}"[:120]
        return text_field("title", title).strip()[:120] or f"Handoff of {source.title}"[:120]

    async def _destination(self, body: dict, source: Session) -> dict:
        provider = text_field("provider", body.get("provider", source.provider))
        model = text_field("model", body.get("model", source.model))
        effort = text_field("effort", body.get("effort", source.effort))
        permission_mode = "default"
        cwd = await folder_field(body.get("cwd", source.cwd))
        return {"provider": provider, "model": model, "effort": effort,
                "permission_mode": permission_mode, "cwd": cwd, "revision": body.get("revision")}

    async def _launch(self, operation_id: str, source: Session, destination: dict, text: str, *, title: str) -> Response:
        async with self._lock:
            self._check_revision(destination["revision"], source)
            operation_id = source.id + ":" + operation_id
            existing = self._operations.get(operation_id)
            if existing is not None:
                # A second confirmation with the same operation returns the first result: at most one destination.
                return JSONResponse({"session_id": existing, "duplicate": True}, status_code=200)
            # The text travels as the new session's first request, so its own turn is the only record.
            created = await manager_call(
                self._manager.create(cwd=destination["cwd"], provider=destination["provider"], model=destination["model"],
                                     effort=destination["effort"], permission_mode=destination["permission_mode"],
                                     title=title, parent_id=source.id), show_message=True)
            try:
                await manager_call(self._manager.turns.send(created.id, text, []), conflict=True, show_message=True)
            except BridgeError:
                # A failed launch keeps the source: close only the half-started destination and report.
                await self._manager.close(created.id)
                raise
            self._operations[operation_id] = created.id
            return JSONResponse({"session_id": created.id, "duplicate": False,
                                 "provider": destination["provider"], "model": destination["model"],
                                 "cwd": destination["cwd"], "title": title}, status_code=201)

    # -- local construction from visible data (blocking; called in a thread) -----

    def _draft(self, session: Session) -> dict:
        """The handoff text, from the session row and its checkpoint. Pure over what the bridge already holds."""
        checkpoint = dict(session.checkpoint)
        edits = [path for path in checkpoint.get("confirmed_edits", []) if isinstance(path, str)]
        task_counts = checkpoint.get("task_counts") if isinstance(checkpoint.get("task_counts"), dict) else {}
        sections = {
            "goal": f"Continue the work of “{session.title}” in {session.cwd}.",
            "decisions": "",
            "completed": self._completed(task_counts, edits),
            "changed_paths": "\n".join(f"- {path}" for path in edits),
            "failed_checks": self._failed(checkpoint.get("last_error_class")),
            "next_action": self._next_action(checkpoint.get("outcome")),
        }
        return {"session_id": session.id, "title": session.title, "cwd": session.cwd,
                "provider": session.provider, "model": session.model, "effort": session.effort,
                "permission_mode": session.permission_mode, "outcome": checkpoint.get("outcome", "unknown"),
                "revision": checkpoint.get("at"), "sections": sections,
                "default_sections": [name for name in HANDOFF_SECTIONS if sections[name].strip()]}

    @staticmethod
    def _completed(task_counts: dict, edits: list[str]) -> str:
        done = task_counts.get("completed")
        lines = []
        if isinstance(done, int) and done:
            lines.append(f"- {done} task(s) marked complete")
        if edits:
            lines.append(f"- {len(edits)} file(s) edited")
        return "\n".join(lines)

    @staticmethod
    def _failed(error_class: object) -> str:
        return f"- Last tool error class: {error_class}" if isinstance(error_class, str) and error_class else ""

    @staticmethod
    def _next_action(outcome: object) -> str:
        if outcome == "in_progress":
            return "The turn was still running: review the uncertain work before continuing."
        if outcome == "interrupted":
            return "The turn was interrupted: inspect what changed, then continue from the last confirmed step."
        return ""

    def _recovery_state(self, session: Session) -> dict:
        """Reconcile the checkpoint with live state. A disconnected browser alone is not a failed run."""
        checkpoint = dict(session.checkpoint)
        # `get` answers only for a session this process still holds; a closed one is gone from it.
        live = self._manager.get(session.id) is not None
        state = session.state
        running = state in ("requesting", "streaming", "waiting_permission")
        outcome = checkpoint.get("outcome", "unknown")
        # Only a resting session whose checkpoint never finished shows recovery; a live turn keeps its state.
        interrupted = live and not running and outcome in ("in_progress", "interrupted")
        uncertain = [tool for tool in checkpoint.get("previous_unfinished_tools", []) if isinstance(tool, dict)]
        confirmed = [path for path in checkpoint.get("confirmed_edits", []) if isinstance(path, str)]
        task_counts = checkpoint.get("task_counts") if isinstance(checkpoint.get("task_counts"), dict) else {}
        outstanding = {name: count for name, count in task_counts.items() if name != "completed" and count}
        last_tool = checkpoint.get("last_tool") if isinstance(checkpoint.get("last_tool"), dict) else None
        # A tool that may have run, an expired approval or an open turn needs inspection before any resend.
        needs_inspection = bool(uncertain) or checkpoint.get("last_error_class") == "permission" or outcome == "in_progress"
        return {"session_id": session.id, "title": session.title, "cwd": session.cwd, "state": state,
                "connection": "open" if live else "closed", "outcome": outcome,
                "revision": checkpoint.get("at"), "interrupted": interrupted,
                "recoverable": interrupted,
                "needs_inspection": needs_inspection, "confirmed_edits": confirmed,
                "uncertain_tools": uncertain, "outstanding": outstanding, "last_tool": last_tool}


def continuation_routes(manager: SessionManager) -> list[BaseRoute]:
    """Handoff and recovery routes, for `UIApi.routes()` to put beside the others."""
    return ContinuationRoutes(manager).routes()
