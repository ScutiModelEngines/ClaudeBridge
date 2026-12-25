"""The Windows folder dialog."""
from __future__ import annotations

import asyncio
import os

from src.errors import BridgeError
from src.server.mode import SERVER
from src.tiers import ROOT
from src.ui.child_process import NO_WINDOW


async def pick_folder(start: str) -> str | None:
    """Ask Windows for a folder. The bridge runs on the same machine as the browser. None when cancelled."""
    if SERVER:
        raise BridgeError(409, "Type the folder path, for example /projects/my-app. The server has no folder window.")
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "pick-folder.ps1"),
            env={**os.environ, "BRIDGE_PICK_START": start},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=NO_WINDOW)
    except OSError:
        raise BridgeError(503, "Unable to open the folder dialog.") from None
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=300)
    except TimeoutError:
        process.kill()
        raise BridgeError(504, "The folder dialog timed out.") from None
    return stdout.decode("utf-8", "replace").strip() or None
