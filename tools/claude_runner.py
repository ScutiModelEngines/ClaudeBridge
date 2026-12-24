"""Runs the installed Claude Code through `claude-bridge.ps1` against a test bridge."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from src.tiers import ROOT
from tools.bridge_under_test import PORT, BridgeUnderTest, Request

RUN_LIMIT = 120  # seconds for one run of Claude Code


@dataclass(frozen=True)
class Run:
    """The outcome of one run of Claude Code."""
    code: int
    output: str
    errors: str
    requests: list[Request]

    def events(self) -> list[dict]:
        found = []
        for line in self.output.splitlines():
            if line.startswith("{"):
                found.append(json.loads(line))
        return found

    def blocks(self, kind: str) -> list[dict]:
        """Content blocks of one type in a stream-json run."""
        return [block for event in self.events() if event.get("type") in ("assistant", "user")
                for block in (event["message"].get("content") or [])
                if isinstance(block, dict) and block.get("type") == kind]

    @property
    def main(self) -> list[Request]:
        return [request for request in self.requests if request.is_main]

    def describe(self) -> str:
        return f"exit {self.code}: {(self.errors or self.output).strip()[-600:]}"


class ClaudeRunner:
    """Starts Claude Code the way a bridge session does, cut off from the user's own setup."""

    def __init__(self, sandbox: Path, server: BridgeUnderTest) -> None:
        self.server = server
        self.folder = sandbox / "project"
        self.folder.mkdir()
        # Variables of a surrounding Claude Code session or of the user would change the result.
        self.env = {name: value for name, value in os.environ.items()
                    if not name.upper().startswith(("CLAUDE", "ANTHROPIC"))}
        self.env.update(BRIDGE_PORT=str(PORT), BRIDGE_AUTH_DIR=str(sandbox / "auth"),
                        CLAUDE_CONFIG_DIR=str(sandbox / "config"),
                        CLAUDE_CODE_MAX_RETRIES="1")  # a broken bridge fails the check at once
        bash = os.environ.get("CLAUDE_CODE_GIT_BASH_PATH") or self._git_bash()
        if bash:
            self.env["CLAUDE_CODE_GIT_BASH_PATH"] = bash

    @staticmethod
    def _git_bash() -> str | None:
        """Git Bash, found above git: "git" can sit in "cmd" or in "mingw64\\bin" of the Git folder."""
        git = shutil.which("git")
        found = (folder / "bin" / "bash.exe" for folder in Path(git).parents) if git else ()
        return next((str(bash) for bash in found if bash.is_file()), None)

    async def run(self, *arguments: str, folder: Path | None = None) -> Run:
        before = len(self.server.requests)
        process = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-File", str(ROOT / "claude-bridge.ps1"), *arguments,
            cwd=folder or self.folder, env=self.env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            output, errors = await asyncio.wait_for(process.communicate(), RUN_LIMIT)
        except asyncio.TimeoutError:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/t", "/f", "/pid", str(process.pid), stdout=asyncio.subprocess.DEVNULL)
            await killer.wait()
            output, errors = await process.communicate()
            errors += f"\nNo answer within {RUN_LIMIT} s.".encode()
        return Run(process.returncode, output.decode(errors="replace"), errors.decode(errors="replace"),
                   self.server.requests[before:])
