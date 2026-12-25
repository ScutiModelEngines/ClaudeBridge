"""Signs the bridge in to Codex through the Codex CLI."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess

from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.server.mode import SERVER, sign_in_hint
from src.ui.child_process import NO_WINDOW

_LOGIN_SECONDS = 300


class CodexLogin:
    def __init__(self) -> None:
        self._process: asyncio.subprocess.Process | None = None
        self._reaper: asyncio.Task[None] | None = None
        self._starting = asyncio.Lock()

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.returncode is None

    async def start(self) -> None:
        """Runs `codex login` for the bridge's own auth folder; it opens the browser. The page polls the list."""
        if SERVER:
            raise BridgeError(409, sign_in_hint("codex login --device-auth"))
        async with self._starting:
            if not self.running:
                program = shutil.which("codex")
                if not program:
                    raise BridgeError(409, "Codex CLI is not installed. Run setup.bat to install it.")
                folder = bridge_dir()
                await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
                try:
                    self._process = await asyncio.create_subprocess_exec(
                        program, "login", env={**os.environ, "CODEX_HOME": str(folder)},
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=NO_WINDOW)
                except OSError:
                    raise BridgeError(503, "Codex CLI could not start.") from None
                self._reaper = asyncio.create_task(self._end(self._process))

    @staticmethod
    async def _end(process: asyncio.subprocess.Process) -> None:
        """A sign-in the person abandons is ended, so the button works again."""
        try:
            await asyncio.wait_for(process.wait(), _LOGIN_SECONDS)
        except TimeoutError:
            await _kill_tree(process)


async def _kill_tree(process: asyncio.subprocess.Process) -> None:
    """End a sign-in and its child processes (a .cmd shim starts node). Windows taskkill walks the tree."""
    pid = getattr(process, "pid", None)
    if os.name == "nt" and isinstance(pid, int):
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/PID", str(pid), "/T", "/F",
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=NO_WINDOW)
            await asyncio.wait_for(killer.wait(), 10)
        except (OSError, TimeoutError):
            pass
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
