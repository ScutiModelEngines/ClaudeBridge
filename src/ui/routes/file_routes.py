"""Files a session made: generated media, and downloads from its folder."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.media_files import MEDIA_TYPES, media_file
from src.ui.routes.manager_calls import session_of
from src.ui.sandbox.connection import ask
from src.ui.sandbox.place import is_sandbox, parse

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager

# Windows can name other types in its registry, and nosniff would then hide a picture.
_SHOWN_TYPES = {**MEDIA_TYPES, "svg": "image/svg+xml"}


class FileRoutes:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/media/{name}", self.media),
            Route("/sessions/{id}/file", self.file),
        ]

    async def media(self, request: Request) -> Response:
        """Serve one file from <bridge dir>/media: a plain file name, an allowed suffix,
        matching content type, nosniff and range requests. Anything else is 404."""
        name = request.path_params["name"]
        file = media_file(name)
        if file is None or not await asyncio.to_thread(file.is_file):
            raise BridgeError(404, "Media file not found.")
        return FileResponse(file, media_type=MEDIA_TYPES[file.suffix[1:].lower()],
                            headers={"x-content-type-options": "nosniff"})

    async def file(self, request: Request) -> Response:
        """Download a file inside the session folder, named by a relative path or a model's sandbox link."""
        session = session_of(self._manager, request)
        name = request.query_params.get("path", "").replace("\\", "/")
        if name.startswith("sandbox:"):
            name = name[len("sandbox:"):]
        name = name.removeprefix("/mnt/data/").lstrip("/")
        if is_sandbox(session.cwd):
            return await self._sandbox_file(session.cwd, name)
        root = Path(session.cwd).resolve()
        if name and ".." not in Path(name).parts:
            for candidate in (root / name, root / Path(name).name):
                try:
                    file = candidate.resolve()
                except (OSError, ValueError):
                    continue
                if file.is_relative_to(root) and await asyncio.to_thread(file.is_file):
                    return FileResponse(file, filename=file.name, media_type=_SHOWN_TYPES.get(file.suffix[1:].lower()),
                                        headers={"x-content-type-options": "nosniff"})
        raise BridgeError(404, "File not found.")

    @staticmethod
    async def _sandbox_file(cwd: str, name: str) -> Response:
        if not name or ".." in Path(name).parts:
            raise BridgeError(404, "File not found.")
        found, data = await ask(parse(cwd), "read", name=name)
        shown = found.get("name")
        if not isinstance(shown, str):
            raise BridgeError(404, "File not found.")
        kind = _SHOWN_TYPES.get(shown.rpartition(".")[2].lower(), "application/octet-stream")
        return Response(data, media_type=kind, headers={"x-content-type-options": "nosniff",
                                                        "content-disposition": f"attachment; filename*=UTF-8''{quote(shown)}"})
