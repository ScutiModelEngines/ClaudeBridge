"""Checks that a model answers on a provider."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from src.default_models import model_argument
from src.ui.child_process import Launcher, kill


class ModelProbe:
    def __init__(self, environment: Callable[..., Awaitable[dict[str, str]]], launcher: Launcher) -> None:
        self._environment = environment
        self._launcher = launcher

    async def probe(self, provider: str, model: str) -> tuple[bool, str]:
        """Ask a model for one word through Claude Code on a provider, to see that the route works. Costs a few tokens."""
        try:
            env = await self._environment(provider, model)
            argument = await asyncio.to_thread(model_argument, provider, model)
            argv = ["claude", "-p", "--model", argument, "--effort", "low", "--output-format", "text",
                    "--no-session-persistence", "--tools", "", "--settings", '{"disableAllHooks":true}']
            process = await self._launcher(argv, env, str(Path.home()))
            try:
                async with asyncio.timeout(45):
                    stdout, stderr = await process.communicate(b"Reply with the single word OK.")
            finally:
                kill(process)
        except TimeoutError:
            return False, "No answer within 45 seconds."
        except (OSError, ValueError):
            return False, "Claude Code could not start."
        text = (stdout or stderr).decode("utf-8", "replace").strip()
        if process.returncode == 0 and text:
            return True, "Answered."
        return False, (text.splitlines() or ["Failed."])[-1][:200]
