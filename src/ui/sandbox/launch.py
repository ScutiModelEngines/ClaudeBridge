"""Starts Claude Code where the folder of the session is."""
from __future__ import annotations

import asyncio
import os

from src.errors import BridgeError
from src.ui.child_process import launch_claude
from src.ui.project import project_context
from src.ui.sandbox.connection import open_agent
from src.ui.sandbox.forge_settings import root_of
from src.ui.sandbox.model_relay import ModelRelay
from src.ui.sandbox.place import is_sandbox, parse
from src.ui.sandbox.sandbox_process import SandboxProcess
from src.ui.sandbox.setup import prepared
from src.ui.sandbox.transcript_copy import TranscriptCopy

_PASSED = {"MCP_TOOL_TIMEOUT", "BRIDGE_PROJECT_HAS_GIT", "AGENT_HOST"}


async def project_of(cwd: str) -> dict:
    if not is_sandbox(cwd):
        return await asyncio.to_thread(project_context, cwd)
    answer = await prepared(parse(cwd))
    return _checked_project(answer.get("project"))


def _checked_project(project: object) -> dict:
    """The answer of project_context; the sandbox is not trusted to have its shape."""
    found = project if isinstance(project, dict) else {}
    names = {key: [str(each) for each in found[key]] if isinstance(found.get(key), list) else []
             for key in ("instructions", "markers")}
    git = found.get("git_root")
    return {"root": str(found.get("root") or ""), "git_root": git if isinstance(git, str) else None, **names}


def _sandbox_environment(env: dict[str, str]) -> tuple[dict[str, str], str | None]:
    """The variables that go into the sandbox, and the bridge address its models are on. No key ever goes in."""
    base = env.get("ANTHROPIC_BASE_URL")
    bridge = f"http://127.0.0.1:{os.environ.get('BRIDGE_PORT') or '29654'}"
    if env.get("ANTHROPIC_API_KEY") or (base and base != bridge and not base.startswith(bridge + "/")):
        raise BridgeError(409, "This provider would put its API key on the server. "
                               "Choose FreeRouter, Codex, OpenAI API or Claude there.")
    kept = {name: value for name, value in env.items()
            if name in _PASSED or name.startswith(("ANTHROPIC_DEFAULT_", "CLAUDE_CODE_"))}
    return kept, base


async def launch(argv: list[str], env: dict[str, str], cwd: str):
    if not is_sandbox(cwd):
        return await launch_claude(argv, env, cwd)
    place = parse(cwd)
    kept, base = _sandbox_environment(env)
    writer: asyncio.StreamWriter | None = None

    async def send(data: bytes) -> None:
        writer.write(data)
        await writer.drain()

    relay = ModelRelay(base, send) if base else None
    if relay:
        kept["ANTHROPIC_AUTH_TOKEN"] = relay.token
    copy = TranscriptCopy(place, await asyncio.to_thread(root_of, place.sandbox))
    resumed = argv[argv.index("--resume") + 1] if "--resume" in argv else None
    try:
        connection, _, _ = await open_agent(place, {
            "op": "run", "argv": argv[1:], "env": kept, "relay": relay is not None,
            "transcript": await asyncio.to_thread(copy.known, resumed)})
    except BaseException:
        if relay:
            await relay.close()
        raise
    writer = connection.stdin
    return SandboxProcess(connection, relay, copy)
