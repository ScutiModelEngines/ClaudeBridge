"""Stops, restarts and updates the bridge itself."""
from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.server.mode import SERVER
from src.tiers import ROOT
from src.ui.child_process import NO_WINDOW, powershell
from src.ui.launch import register_start_link

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager


class BridgeRoutes:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager
        self._stop_lock = asyncio.Lock()
        self._stopping: asyncio.Task[None] | None = None

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/stop", self.stop_bridge, methods=["POST"]),
            Route("/restart", self.restart_bridge, methods=["POST"]),
            Route("/update", self.update_status),
            Route("/update", self.update_apply, methods=["POST"]),
            Route("/update/log", self.update_log),
        ]

    @staticmethod
    def _require_browser(request: Request) -> None:
        """Lifecycle calls are for the web UI only; a session calling them would kill itself mid-task."""
        if not request.headers.get("origin"):
            raise BridgeError(403, "Only the web UI can restart or stop the bridge.")

    def _ensure_idle(self) -> None:
        """Restarting or stopping while a turn runs would kill it mid-task, including the caller's own session."""
        if any(session.state in ("requesting", "streaming", "waiting_permission")
               for session in self._manager.list()):
            raise BridgeError(409, "A session is still working. Wait for it to finish or stop it first.")

    async def stop_soon(self) -> None:
        """Close every session and exit, a moment after the answer left. The marker lets setup.bat close without a
        pause."""
        async def stop() -> None:
            await asyncio.sleep(0.3)
            await self._manager.shutdown()
            os._exit(0)
        async with self._stop_lock:
            if self._stopping is not None:
                return
            try:
                await asyncio.to_thread((ROOT / ".bridge.restart").write_text, "restart", encoding="ascii")
            except OSError:
                pass  # a visible terminal then shows its pause once
            self._stopping = asyncio.create_task(stop())

    async def stop_bridge(self, request: Request) -> Response:
        """Stop the whole bridge, as Ctrl+C in its terminal does. Answers the link that starts it again, or null."""
        self._require_browser(request)
        if SERVER:
            raise BridgeError(409, "Docker starts the bridge again at once. Stop its container on the server instead.")
        self._ensure_idle()
        link = await asyncio.to_thread(register_start_link, request.url.port or 29654)
        await self.stop_soon()
        return JSONResponse({"start": link})

    async def restart_bridge(self, request: Request) -> Response:
        """Stop the bridge and start it again in the background, on the current code."""
        self._require_browser(request)
        self._ensure_idle()
        await self._relaunch(request.url.port or 29654, "Unable to restart the bridge.", "-NoUpdate")
        return Response(status_code=204)

    async def update_status(self, request: Request) -> Response:
        """Whether a newer release exists, asked of tools/update.ps1 so that the download rules stay in one place."""
        if SERVER:
            return JSONResponse({"available": False, "message": "The server version is updated by deploying it again."})
        try:
            process = await asyncio.create_subprocess_exec(
                *powershell(ROOT / "tools" / "update.ps1", "-Check"), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=NO_WINDOW)
            async with asyncio.timeout(60):
                stdout, _ = await process.communicate()
        except (OSError, TimeoutError):
            raise BridgeError(503, "Unable to check for an update.") from None
        text = stdout.decode("utf-8", "replace").strip()
        if process.returncode not in (0, 2):
            raise BridgeError(502, text or "Unable to check for an update.")
        return JSONResponse({"available": process.returncode == 2, "message": text})

    async def update_apply(self, request: Request) -> Response:
        """Update and start again."""
        self._require_browser(request)
        if SERVER:
            raise BridgeError(409, "The server version is updated by deploying it again.")
        self._ensure_idle()
        await self._relaunch(request.url.port or 29654, "Unable to start the update.")
        return Response(status_code=204)

    async def _relaunch(self, port: int, failure: str, *switches: str) -> None:
        """A detached script waits for this process to end, so it survives it, then starts the bridge again.
        In the container, Docker does it."""
        if SERVER:
            return await self.stop_soon()
        script = ROOT / "tools" / "apply-update.ps1"
        flags = 0x00000200 | NO_WINDOW if os.name == "nt" else 0  # a process group of its own
        try:
            await asyncio.create_subprocess_exec(
                *powershell(script, "-Port", str(port), *switches),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=flags)
        except OSError:
            raise BridgeError(503, failure) from None
        await self.stop_soon()

    async def update_log(self, request: Request) -> Response:
        """What the last update said, once; the page reads it when the bridge is back."""
        log = ROOT / ".update.log"
        try:
            text = await asyncio.to_thread(log.read_text, encoding="utf-8-sig")
            await asyncio.to_thread(log.unlink)
        except OSError:
            text = ""
        return JSONResponse({"log": text.strip()})
