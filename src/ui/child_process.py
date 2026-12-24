"""Child processes without a console window: the bridge is hidden, so one would flash."""
from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
Launcher = Callable[[list[str], dict[str, str], str], Awaitable[asyncio.subprocess.Process]]


def powershell(script: Path, *args: str) -> list[str]:
    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args]


async def launch_claude(argv: list[str], env: dict[str, str], cwd: str) -> asyncio.subprocess.Process:
    executable = "claude.exe" if os.name == "nt" else "claude"
    path = await asyncio.to_thread(shutil.which, executable)
    if path is None:
        raise FileNotFoundError("Claude Code executable was not found")
    return await asyncio.create_subprocess_exec(
        path, *argv[1:], env=env, cwd=cwd, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=16 * 1024 * 1024,
        creationflags=NO_WINDOW,
    )


def kill(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
