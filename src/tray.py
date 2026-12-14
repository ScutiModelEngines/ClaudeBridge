"""Run the native Windows tray alongside the bridge."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from src.tiers import ROOT

log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def windows_tray(port: int, stop_bridge: Callable[[], Awaitable[None]]) -> AsyncIterator[None]:
    """Accept shutdown requests over a private pipe and close the tray on exit."""
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass",
            "-File", str(ROOT / "tools" / "tray.ps1"), "-Port", str(port),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
    except OSError as error:
        log.warning("Could not start ClaudeBridge tray: %s", error)
        yield
        return

    async def watch() -> None:
        if (await process.stdout.readline()).strip() == b"stop":
            await stop_bridge()
        status = await process.wait()
        if status:
            log.warning("ClaudeBridge tray exited with status %s", status)

    watcher = asyncio.create_task(watch())
    try:
        yield
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(asyncio.shield(watcher), timeout=3)
        except TimeoutError:
            with suppress(ProcessLookupError):
                process.kill()
            await watcher
