"""Runs the PowerShell scripts of the routers as a person would."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from src.tiers import ROOT
from tools.claude_runner import ClaudeRunner
from tools.fake_router import FAKE_KEY


async def powershell(runner: ClaudeRunner, script: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-Command", script, cwd=ROOT, env=runner.env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    output, errors = await asyncio.wait_for(process.communicate(), 15)
    assert process.returncode == 0 and not errors, output.decode(errors="replace") + errors.decode(errors="replace")
    return output.decode(errors="replace")


async def setup(runner: ClaudeRunner, answers: list[str], key: str = FAKE_KEY) -> str:
    """Feed deterministic setup inputs without invoking Read-Host on redirected stdin."""
    lines = ", ".join("'" + answer + "'" for answer in answers)
    secret = f"ConvertTo-SecureString '{key}' -AsPlainText -Force" if key else "New-Object Security.SecureString"
    script = f"""
    $global:routerFixtureAnswers = New-Object 'Collections.Generic.Queue[string]'
    @({lines}) | ForEach-Object {{ $global:routerFixtureAnswers.Enqueue($_) }}
    function Read-Host($Prompt, [switch]$AsSecureString) {{
        if ($AsSecureString) {{ Write-Host $Prompt; return {secret} }}
        $global:routerFixtureAnswers.Dequeue()
    }}
    & './tools/router-setup.ps1'
    exit $LASTEXITCODE
"""
    return await powershell(runner, script)


async def pick(runner: ClaudeRunner, project: Path, *arguments: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-File", str(ROOT / "tools" / "pick-conversation.ps1"),
        "-Folder", str(project), *arguments, env=runner.env,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    output, errors = await asyncio.wait_for(process.communicate(), 10)
    assert process.returncode == 0 and not errors, errors.decode(errors="replace")
    return output.decode(errors="replace").strip()


async def converse(runner: ClaudeRunner, lines: list[str], *arguments: str) -> list[dict]:
    """One running session that gets the lines one by one, as a person types them. Returns each line's result."""
    process = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-File", str(ROOT / "claude-bridge.ps1"), *arguments, "-p",
        "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", cwd=runner.folder,
        env=runner.env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2 ** 24)
    results = []
    try:
        for line in lines:
            message = {"type": "user", "message": {"role": "user", "content": line}}
            process.stdin.write(f"{json.dumps(message)}{chr(10)}".encode())
            await process.stdin.drain()
            # A switch answers twice: for "/provider" and for the "/model" it runs afterwards.
            left = 2 if line.startswith("/provider ") else 1
            while left:
                answer = await asyncio.wait_for(process.stdout.readline(), 40)
                assert answer, f"The session ended at {line!r}: {results}"
                if answer.startswith(b"{") and json.loads(answer).get("type") == "result":
                    if left == 2 or not line.startswith("/provider "):
                        results.append(json.loads(answer))
                    left -= 1
        process.stdin.close()
        await asyncio.wait_for(process.wait(), 20)
    finally:
        if process.returncode is None:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/t", "/f", "/pid", str(process.pid), stdout=asyncio.subprocess.DEVNULL)
            await killer.wait()
    return results
