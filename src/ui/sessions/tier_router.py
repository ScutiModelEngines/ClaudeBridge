"""Picks the model tier of a prompt for sessions with `auto` on."""
from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from src.default_models import model_argument
from src.freemodels_choices import BY_TIER
from src.ui.child_process import Launcher, kill
from src.ui.providers.provider_ids import PROVIDERS
from src.ui.titles import ISOLATED

# As the terminal band asks it: "auto" never picks Extreme.
_PROMPT = "\n".join((
    "You choose the model for a coding assistant request. Answer with one word only.",
    "haiku: a lookup, a short question, a rename or another trivial step.",
    "sonnet: ordinary coding, a normal bug fix, tests, documentation.",
    "opus: architecture, hard debugging, a large change across files, or high risk.",
))
# After the request: a weak model follows what it read last, and would answer the request itself.
_QUESTION = "Do not answer the request. Which model fits it: haiku, sonnet or opus? One word."


class TierRouter:
    def __init__(self, environment: Callable[..., Awaitable[dict[str, str]]], launcher: Launcher,
                 settings: Callable[[], Awaitable[dict]]) -> None:
        self._environment = environment
        self._launcher = launcher
        self._settings = settings

    async def chosen(self) -> tuple[str, str] | None:
        """The provider and model that Settings name for the pick. None: the chat's own Light tier."""
        settings = await self._settings()
        provider, model = settings["auto_provider"], settings["auto_model"]
        return (provider, model) if provider in PROVIDERS and isinstance(model, str) and model else None

    async def pick(self, provider: str, text: str) -> str | None:
        """The tier that fits a prompt of a chat on `provider`. None when there is no usable answer."""
        light = BY_TIER["haiku"] if provider == "freemodels" else "haiku"
        picker, model = await self.chosen() or (provider, light)
        try:
            async with asyncio.timeout(20):
                return await self._ask(picker, model, text)
        except (OSError, ValueError, TimeoutError):
            return None

    async def _ask(self, provider: str, model: str, text: str) -> str | None:
        env = {**await self._environment(provider, model), **ISOLATED}
        env["CLAUDE_CODE_DISABLE_TERMINAL_TITLE"] = "1"  # else Claude Code names this session too, with a call of its own
        argument = await asyncio.to_thread(model_argument, provider, model)
        argv = ["claude", "-p", "--model", argument, "--effort", "low", "--output-format", "text",
                "--system-prompt", _PROMPT, "--no-session-persistence", "--tools", "", "--strict-mcp-config",
                "--disable-slash-commands", "--settings", '{"disableAllHooks":true}']
        process = await self._launcher(argv, env, str(Path.home()))
        try:
            stdout, _ = await process.communicate(f"<request>\n{text[:4000]}\n</request>\n\n{_QUESTION}".encode("utf-8"))
        finally:
            kill(process)
        if process.returncode != 0:  # an error message can hold the name of a tier
            return None
        word = re.search(r"\b(haiku|sonnet|opus)\b", stdout.decode("utf-8", "replace"), re.IGNORECASE)
        return word.group(1).lower() if word else None
