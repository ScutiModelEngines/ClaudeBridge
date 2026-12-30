"""Starts and ends the Claude Code process of a session."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from src.default_models import DEFAULT, model_argument
from src.mcp_servers.catalog import claude_args
from src.tiers import ROOT
from src.ui.child_process import Launcher, kill
from src.ui.conversations.transcript import carried_totals
from src.ui.events import MapState, total_output, total_tokens
from src.ui.project_profiles import identity_of, find
from src.ui.sandbox.launch import project_of
from src.ui.sandbox.forge_settings import native_path
from src.ui.sandbox.place import is_sandbox
from src.ui.session_policy import RUNTIME_DEFAULTS, SHOW_HINT, session_prompt
from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.saved_conversations import SavedConversations
from src.ui.sessions.stream_reader import StreamReader

_GUARD_MOD = ROOT / "mods" / "session-guard"


async def _arguments(active: ActiveSession) -> list[str]:
    """The command line of the next start. A pending copy or rewind is used up by it."""
    settings = active.session
    model = await asyncio.to_thread(model_argument, settings.provider, settings.model)
    cwd = await asyncio.to_thread(native_path, settings.cwd)
    argv = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json",
            "--verbose", "--include-partial-messages", "--replay-user-messages", "--model", model, "--effort", settings.effort,
            "--permission-mode", settings.permission_mode, "--permission-prompt-tool", "stdio",
            "--append-system-prompt", f"{session_prompt(cwd, settings.project, settings.provider)} {SHOW_HINT}"]
    if settings.claude_session_id:
        argv.extend(("--resume", settings.claude_session_id))
        if active.fork:
            argv.append("--fork-session")  # a copy of the conversation under a new id, the original stays as it is
            active.fork = False
        if active.resume_at:
            argv.extend(("--resume-session-at", active.resume_at))
            active.resume_at = None
    if is_sandbox(settings.cwd):
        return argv  # the MCP servers and the mod are files of this computer
    try:
        profile = await asyncio.to_thread(lambda: find(identity_of(settings.cwd)))
        if profile:
            argv.extend(await asyncio.to_thread(claude_args, settings.provider, list(profile.mcps)))
        else:
            argv.extend(await asyncio.to_thread(claude_args, settings.provider))
    except Exception:  # a session starts without the servers rather than not at all
        pass
    if _GUARD_MOD.is_dir():
        argv.append(f"--plugin-dir={_GUARD_MOD}")
    return argv


class SessionProcess:
    def __init__(self, launcher: Launcher, environment: Callable[..., Awaitable[dict[str, str]]],
                 conversations: SavedConversations, reader: StreamReader) -> None:
        self._launcher = launcher
        self._environment = environment
        self._conversations = conversations
        self._reader = reader

    async def start(self, active: ActiveSession) -> None:
        await self._conversations.restore(active)
        settings = active.session
        settings.project = await project_of(settings.cwd)
        env = await self._environment(settings.provider, settings.model)
        if not settings.parent_id and settings.provider in ("codex", "openai"):
            env.setdefault("ANTHROPIC_CUSTOM_HEADERS", "X-Bridge-Failover: eligible")
        for name, value in RUNTIME_DEFAULTS.items():
            env.setdefault(name, value)
        env["BRIDGE_PROJECT_HAS_GIT"] = "1" if settings.project.get("git_root") else "0"
        env.pop("CLAUDE_CODE_BRIDGE_NATIVE", None)
        env["AGENT_HOST"] = "Bridge"  # as cli.bat: the person's hooks log it as the host
        env["CLAUDE_CODE_ENABLE_TODO_TOOLS"] = "1"  # as cli.bat: Claude Code offers its task tools to a few models only
        carried = await asyncio.to_thread(carried_totals, settings.claude_session_id) if settings.claude_session_id else {}
        argv = await _arguments(active)
        process = await self._launcher(argv, env, settings.cwd)
        active.process = process
        active.reload_notice = False
        active.mapping = MapState(tasks=active.mapping.tasks, todo_shown=active.mapping.todo_shown,
                                  last_total_cost=float((carried or {}).get("totalCostUSD") or 0),
                                  last_total_tokens=None if carried is None else total_tokens(carried),
                                  last_total_output=total_output(carried or {}))
        active.refreshing_context = False
        active.compacting = False
        active.context_due = False
        active.loop_interrupt = False
        active.reader = asyncio.create_task(self._reader.read(active, process))
        active.status("idle", force=True)

    async def restart(self, active: ActiveSession) -> None:
        try:
            await self.start(active)
        except Exception:
            active.status("error")
            raise

    async def terminate(self, active: ActiveSession) -> None:
        process, reader = active.process, active.reader
        active.process = None
        active.reader = None
        active.permissions.clear()
        active.edit_candidates.clear()
        active.drop_steering()
        active.end_background()
        if process is not None:
            kill(process)
            if reader is not None:
                await asyncio.shield(reader)
