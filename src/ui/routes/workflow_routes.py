"""The task plan of a conversation, for the browser and for /bridge-session in the terminal."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.conversations.conversation_files import SESSION_ID
from src.ui.conversations.transcript import resume_info
from src.ui.request_fields import folder_field, json_body, text_field
from src.ui.routes.freemodels_check import check_model
from src.ui.routes.manager_calls import manager_call, session_of
from src.ui.workflow_runner import WorkflowRunner

if TYPE_CHECKING:
    from src.ui.sessions.session import Session
    from src.ui.sessions.session_manager import SessionManager
    from src.ui.store import Store

WORKFLOW_FIELDS = {"action", "title", "prompt", "model", "files", "depends_on", "task_id", "plan", "review", "request_id",
                   "behavior", "message", "provider", "effort"}


class WorkflowRoutes:
    def __init__(self, manager: SessionManager, store: Store) -> None:
        self._manager = manager
        self._runner = WorkflowRunner(manager, store)
        self._lock = asyncio.Lock()

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/sessions/{id}/workflow", self.workflow),
            Route("/sessions/{id}/workflow", self.workflow_change, methods=["POST"]),
            Route("/terminal/{id}/workflow", self.terminal_workflow, methods=["POST"]),
        ]

    async def workflow(self, request: Request) -> Response:
        return await self._tasks(session_of(self._manager, request))

    async def workflow_change(self, request: Request) -> Response:
        parent = session_of(self._manager, request)
        body = await json_body(request, WORKFLOW_FIELDS)
        return await self._change(parent, body, request)

    async def terminal_workflow(self, request: Request) -> Response:
        """Native CLI parent: do not launch or resume its conversation in the web process."""
        session_id = request.path_params["id"]
        if not SESSION_ID.fullmatch(session_id):
            raise BridgeError(400, "Invalid conversation ID.")
        body = await json_body(request, WORKFLOW_FIELDS)
        info = await asyncio.to_thread(resume_info, session_id)
        if not info or not info.get("cwd"):
            raise BridgeError(404, "No saved terminal conversation. Send a prompt first.")
        cwd = await folder_field(info["cwd"])
        provider = text_field("provider", body.pop("provider", None))
        effort = text_field("effort", body.pop("effort", "medium"))
        current = next((session for session in self._manager.list() if session.claude_session_id == session_id), None)
        # Task sessions always run with bypass permissions, whatever the caller sends.
        parent = SimpleNamespace(id=current.id if current else "terminal-" + session_id, cwd=cwd, provider=provider,
                                 effort=effort, permission_mode="bypassPermissions", claude_session_id=session_id)
        if body.get("action") == "list":
            return await self._tasks(parent)
        return await self._change(parent, body, request)

    async def close_session(self, session: Session) -> None:
        async with self._lock:
            await self._runner.interrupt_tasks_of(session)
            await manager_call(self._manager.close(session.id))

    async def _tasks(self, parent) -> Response:
        async with self._lock:
            return JSONResponse(await self._runner.tasks_of(parent))

    async def _change(self, parent, body: dict, request: Request) -> Response:
        async with self._lock:
            try:
                return JSONResponse(await self._runner.change(
                    parent, body, lambda provider, model: check_model(request, provider, model)))
            except ValueError as error:
                raise BridgeError(409, str(error)) from None
