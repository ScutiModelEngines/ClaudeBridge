"""The saved conversations, and what they say about past work."""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.bridge_folder import bridge_dir
from src.errors import BridgeError
from src.tiers import ROOT
from src.ui.child_process import NO_WINDOW, powershell
from src.ui.conversations.conversation_files import SESSION_ID, claude_dir
from src.ui.conversations.recent import recent_conversations
from src.ui.conversations.running import is_open
from src.ui.insights import diagnostics, recent_insights

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager


def _to_trash(transcript: Path) -> None:
    """Where there is no Recycle Bin. As in tools/recycle.ps1, the folder beside the transcript goes first. Blocking."""
    trash = bridge_dir() / "trash"
    trash.mkdir(parents=True, exist_ok=True)
    for path in (transcript.with_suffix(""), transcript):
        if path.exists():
            shutil.move(path, trash / path.name)


class HistoryRoutes:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/history", self.history),
            Route("/history/{id}", self.delete, methods=["DELETE"]),
            Route("/insights", self.insights),
            Route("/diagnostics", self.diagnostics),
        ]

    async def history(self, request: Request) -> Response:
        known = {session.claude_session_id for session in self._manager.list() if session.claude_session_id}
        return JSONResponse(await asyncio.to_thread(recent_conversations, known))

    async def delete(self, request: Request) -> Response:
        """Move a saved conversation to the Recycle Bin, as cli.bat's list does."""
        session_id = request.path_params["id"]
        if not SESSION_ID.fullmatch(session_id):
            raise BridgeError(400, "Invalid conversation ID.")
        if any(session.claude_session_id == session_id for session in self._manager.list()):
            raise BridgeError(409, "A session here has this conversation. Close that session first.")
        found = await asyncio.to_thread(lambda: next(claude_dir("projects").glob(f"*/{session_id}.jsonl"), None))
        if found is None:
            raise BridgeError(404, "Conversation not found.")
        if await asyncio.to_thread(is_open, session_id):
            raise BridgeError(409, "Not deleted: it is open in a running session. Close that one first.")
        if os.name != "nt":
            try:
                await asyncio.to_thread(_to_trash, found)
            except OSError:
                raise BridgeError(503, "Unable to move the conversation to the trash.") from None
            return Response(status_code=204)
        try:
            process = await asyncio.create_subprocess_exec(
                *powershell(ROOT / "tools" / "recycle.ps1", "-Transcript", str(found)),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=NO_WINDOW)
            code = await asyncio.wait_for(process.wait(), timeout=60)
        except (OSError, TimeoutError):
            raise BridgeError(503, "Unable to move the conversation to the Recycle Bin.") from None
        if code != 0:
            raise BridgeError(503, "Not deleted: the Recycle Bin refused it.")
        return Response(status_code=204)

    async def insights(self, request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(recent_insights, claude_dir("projects")))

    async def diagnostics(self, request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(diagnostics, ROOT, claude_dir("projects")))
