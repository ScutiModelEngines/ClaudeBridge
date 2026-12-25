"""Signs Claude Code in."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess

from src.errors import BridgeError
from src.server.mode import SERVER, sign_in_hint


async def open_claude_login() -> None:
    """Opens `claude /login` in a terminal tab: Claude Code owns its login and asks its questions there."""
    if SERVER:
        raise BridgeError(409, sign_in_hint("claude /login"))
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("ANTHROPIC", "CLAUDE_CODE_"))}
    if shutil.which("claude") is None:
        raise BridgeError(409, "Claude Code is not installed. Run setup.bat to install it.")
    argv = (["wt", "-w", "claude-bridge", "new-tab", "--title", "Claude login", "claude", "/login"]
            if shutil.which("wt") else ["cmd", "/c", "start", "Claude login", "claude", "/login"])
    try:
        await asyncio.to_thread(subprocess.Popen, argv, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise BridgeError(503, "The terminal could not start.") from None
