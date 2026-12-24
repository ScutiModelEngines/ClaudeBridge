"""Picks the model tier of a prompt for sessions saved with `auto`. Switched off for now: nothing calls it."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable

from src.ui.child_process import Launcher, kill

# As the terminal band asks it: "auto" never picks Extreme.
_PROMPT = "\n".join((
    "You choose the model for a coding assistant request. Answer with one word only.",
    "haiku: a lookup, a short question, a rename or another trivial step.",
    "sonnet: ordinary coding, a normal bug fix, tests, documentation.",
    "opus: architecture, hard debugging, a large change across files, or high risk.",
))


class TierRouter:
    def __init__(self, environment: Callable[..., Awaitable[dict[str, str]]], launcher: Launcher) -> None:
        self._environment = environment
        self._launcher = launcher

    async def pick(self, provider: str, model: str, cwd: str, text: str) -> str:
        """The tier that fits a prompt, asked of the provider's Light tier. Standard when unclear."""
        try:
            env = await self._environment(provider, model)
            argv = ["claude", "-p", "--model", "haiku", "--effort", "low", "--output-format", "text",
                    "--no-session-persistence", "--tools", "", "--settings", '{"disableAllHooks":true}']
            process = await self._launcher(argv, env, cwd)
            try:
                async with asyncio.timeout(20):
                    stdout, _ = await process.communicate((_PROMPT + "\n\nRequest:\n" + text[:4000]).encode("utf-8"))
            finally:
                kill(process)
            word = re.search(r"\b(haiku|sonnet|opus)\b", stdout.decode("utf-8", "replace"), re.IGNORECASE)
            return word.group(1).lower() if word else "sonnet"
        except (OSError, ValueError, TimeoutError):
            return "sonnet"
