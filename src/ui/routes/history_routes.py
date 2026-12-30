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
from src.ui.conversations.search import (Found, live_hits, matches_filters, merge, open_rows, search_conversation,
                                         searchable)
from src.ui.insights import diagnostics, recent_insights
from src.ui.request_fields import json_body, text_field

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager

SEARCH_FIELDS = {"query", "folder", "provider", "cursor"}
PAGE = 20


def filter_field(field: str, value: object) -> str:
    """A search filter: a plain string, where empty means "no filter". Not a CHOICES field, so it is not restricted."""
    if not isinstance(value, str):
        raise BridgeError(400, f"{field} must be a string.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise BridgeError(400, f"{field} must contain valid Unicode.") from None
    return value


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
            Route("/history/search", self.search, methods=["POST"]),
            Route("/history/{id}", self.delete, methods=["DELETE"]),
            Route("/insights", self.insights),
            Route("/diagnostics", self.diagnostics),
        ]

    async def history(self, request: Request) -> Response:
        known = {session.claude_session_id for session in self._manager.list() if session.claude_session_id}
        return JSONResponse(await asyncio.to_thread(recent_conversations, known))

    async def search(self, request: Request) -> Response:
        """Open and saved chats that match the query in the body, one page at a time, keyed by conversation id.
        A protected call: the page sends X-Bridge-UI, and the query never rides in the address."""
        body = await json_body(request, SEARCH_FIELDS)
        query = text_field("query", body.get("query", "")).strip()
        folder = filter_field("folder", body.get("folder", ""))
        provider = filter_field("provider", body.get("provider", ""))
        cursor = body.get("cursor")
        offset = cursor if type(cursor) is int and cursor >= 0 else 0
        if not query:
            return JSONResponse({"schema": 1, "total": 0, "cursor": None, "next": None, "results": []})
        return JSONResponse(await asyncio.to_thread(self._found, query, folder, provider, offset, open_rows(self._manager)))

    def _found(self, query: str, folder: str, provider: str, offset: int, live_sessions: list) -> dict:
        """Read every candidate transcript and the open sessions, merge them by id and cut one page. Blocking."""
        held = {row[0] for row in live_sessions if row[-1]}
        saved: list[Found] = []
        for path in searchable(held):
            found = search_conversation(path, query)
            if found is not None:
                saved.append(found)
        live: list[Found] = []
        titles: dict[str, str] = {}
        for key, title, cwd, session_provider, modified, messages in live_sessions:
            titles[key] = title
            in_title = query.casefold() in title.casefold()
            hit = live_hits(key, messages, query)
            if hit is None and not in_title:
                continue
            found = hit or Found(key, title, cwd, session_provider, modified, "title", False)
            found.title, found.cwd, found.provider, found.modified = title, cwd, session_provider, modified
            if in_title:
                found.match = "both" if found.hits else "title"
            live.append(found)
        merged = [found for found in merge(saved, live, titles) if matches_filters(found, folder, provider)]
        page = merged[offset:offset + PAGE]
        following = offset + PAGE if offset + PAGE < len(merged) else None
        return {"schema": 1, "total": len(merged), "cursor": offset, "next": following,
                "results": [found.as_dict() for found in page]}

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
