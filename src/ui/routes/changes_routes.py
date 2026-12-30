"""The files one session's successful edits touched, read-only.

`changes_routes(manager)` is registered in `UIApi._groups` beside the other groups."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.request_body import read_body
from src.ui.request_fields import text_field
from src.ui.routes.manager_calls import session_of
from src.ui.session_changes import summarize

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager


class ChangesRoutes:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    def routes(self) -> list[BaseRoute]:
        return [Route("/sessions/{id}/changes", self.changes)]

    async def changes(self, request: Request) -> Response:
        """Group this session's recorded edits by path, optionally for one turn. Reads no file contents."""
        session = session_of(self._manager, request)
        turn = request.query_params.get("turn", "")
        edits = self._manager.recorded_edits(session.id)
        if turn:
            edits = [event for event in edits if event.get("turn") == turn]
        report = await asyncio.to_thread(summarize, session.id, session.cwd, session.checkpoint, edits)
        return JSONResponse(report)


def changes_routes(manager: SessionManager) -> list[BaseRoute]:
    return ChangesRoutes(manager).routes()
