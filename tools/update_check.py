"""Check what a Claude Code update broke: `uv run python -m tools.update_check`.

Runs the installed Claude Code through `claude-bridge.ps1` against the bridge on a test port, with a fake backend in
place of Codex: no plan quota, no ChatGPT login. Claude Code gets a new config folder, so your settings, hooks and
conversations stay untouched. Some of what the bridge relies on is Claude Code's wording or a temporary setting,
which an update can change without any message. The exit code is 1 when a check fails.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

from src.stream_map import SUMMARY_SIGNATURE
from src.tiers import ROOT, load_tiers
from tools.bridge_under_test import BLOCK_REASON, WINDOW, BridgeUnderTest, prepare
from tools.claude_runner import RUN_LIMIT, ClaudeRunner

OLD_RULE = "branch first"
NEW_RULE = "Commit and push on the current branch"
CREDIT = "noreply@anthropic.com"


class UpdateCheck:
    """The checks, one method for each thing an update could break."""

    STREAM = ("--output-format", "stream-json", "--verbose")

    def __init__(self, sandbox: Path, server: BridgeUnderTest) -> None:
        self.sandbox = sandbox
        self.server = server
        self.claude = ClaudeRunner(sandbox, server)
        self.tiers = load_tiers()
        self.failed = 0

    def expect(self, label: str, ok: bool, detail: str = "") -> None:
        self.failed += not ok
        print(f"{label:62} {'ok' if ok else 'FAIL'}", flush=True)
        if not ok and detail:
            print(f"    {detail}", flush=True)

    async def mods(self) -> None:
        for folder in sorted((ROOT / "mods").iterdir()):
            for action in ("validate", "test"):
                process = await asyncio.create_subprocess_exec(
                    shutil.which("claude"), "plugin", action, str(folder), env=self.claude.env,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
                output, _ = await asyncio.wait_for(process.communicate(), RUN_LIMIT)
                self.expect(f"mod {folder.name}: {action}", process.returncode == 0,
                            output.decode(errors="replace").strip()[-600:])

    async def session(self) -> None:
        run = await self.claude.run("-p", "CHECK-HELLO", *self.STREAM)
        answered = run.code == 0 and bool(run.main)
        self.expect("a session answers through the bridge", answered, run.describe())
        if not answered:
            return
        request = run.main[0]
        self.expect("the session has the Bash tool",
                    any(tool.get("name") == "Bash" for tool in request.body["tools"]),
                    "set CLAUDE_CODE_GIT_BASH_PATH to Git's bash.exe: the checks below need it")
        tools = json.dumps(request.body["tools"])
        self.expect("push rule: Claude Code's sentence is replaced",
                    NEW_RULE in tools and OLD_RULE not in tools, "mods/push-current-branch no longer matches")
        self.expect("commit credit: the model gets no credit line", CREDIT not in json.dumps(request.body),
                    "see \"attribution\" in the bridge settings files")
        self.expect("prompt band: the mod reads the plan limits", "/quota" in self.server.paths)
        self.expect("auto mode: checks are not asked of the server", "safeguards" not in request.body)
        if (ROOT / ".fullview").exists():
            print("quiet view: task tools skipped, quiet view is switched off")
        else:
            names = {tool.get("name") for tool in request.body["tools"]}
            self.expect("quiet view: the model has the task tools", {"TaskCreate", "TaskUpdate"} <= names,
                        f"see CLAUDE_CODE_ENABLE_TODO_TOOLS in claude-bridge.ps1. Tools: {sorted(names)}")
        thoughts = run.blocks("thinking")
        self.expect("reasoning summary arrives as a thinking block",
                    any(block.get("signature") == SUMMARY_SIGNATURE for block in thoughts),
                    f"thinking blocks: {thoughts}")
        session_id = next((event["session_id"] for event in run.events() if event.get("session_id")), "")
        other = await self.claude.run("-p", "CHECK-HELLO", "--resume", session_id, "--model", "claude-haiku-5-5")
        self.expect("another model: the thinking blocks are left out",
                    bool(other.main) and "text" in other.main[0].history_blocks()
                    and "thinking" not in other.main[0].history_blocks(),
                    other.describe() if not other.main else f"history: {other.main[0].history_blocks()}")

    async def credit_control(self) -> None:
        """Without the setting the credit text must show up; else the check above proves nothing."""
        settings = self.sandbox / "no-attribution.json"
        settings.write_text("{}", encoding="utf-8")
        run = await self.claude.run("-p", "CHECK-HELLO", f"--settings={settings}")
        self.expect("commit credit: the check still recognizes the line",
                    bool(run.main) and CREDIT in json.dumps(run.main[0].body),
                    "Claude Code words the credit differently now: update CREDIT")

    async def window(self) -> None:
        expected = f"/ {WINDOW // 1000}k"
        for label, arguments in (("", ()), (" with a [1m] model", ("--model", "opus[1m]"))):
            run = await self.claude.run("-p", "/context", *arguments)
            shown = next((line for line in run.output.splitlines() if "Tokens:" in line), run.describe())
            self.expect(f"context window comes from the model list{label}", expected in shown,
                        f"expected \"{expected}\" in: {shown}")

    async def resume(self) -> None:
        start = self.tiers.get("sonnet")
        tier = next((name for name in ("haiku", "opus", "fable") if self.tiers.get(name) != start), None)
        if tier is None:
            print("--continue keeps the model: skipped, all tiers use one model")
            return
        folder = self.sandbox / "resume"
        folder.mkdir()
        await self.claude.run("-p", "CHECK-HELLO", "--model", tier, folder=folder)
        run = await self.claude.run("-p", "CHECK-HELLO", "--continue", folder=folder)
        used = run.main[0].payload["model"] if run.main else None
        self.expect("--continue keeps the model of the conversation", used == self.tiers[tier],
                    f"expected {self.tiers[tier]}, got {used}. {run.describe()}")

    async def auto_mode(self) -> None:
        for marker, label, wanted, failed in (("CHECK-ALLOW", "an allowed command runs", "42", False),
                                              ("CHECK-BLOCK", "a blocked command is denied", BLOCK_REASON, True)):
            run = await self.claude.run("-p", marker, "--permission-mode", "auto", *self.STREAM)
            asked = any("<block>" in request.payload["instructions"] for request in run.requests)
            results = run.blocks("tool_result")
            ok = (asked and len(results) == 1 and bool(results[0].get("is_error")) is failed
                  and wanted in json.dumps(results[0].get("content")))
            self.expect(f"auto mode: {label}", ok,
                        f"model asked: {asked}, tool results: {json.dumps(results)[:400]}. {run.describe()[:300]}")

    async def run(self) -> int:
        for check in (self.mods, self.session, self.credit_control, self.window, self.resume, self.auto_mode):
            await check()
        return self.failed


async def main() -> int:
    claude = shutil.which("claude")
    if not claude:
        raise SystemExit("Claude Code (claude) is not on PATH.")
    version = await asyncio.create_subprocess_exec(claude, "--version", stdout=asyncio.subprocess.PIPE)
    print((await version.communicate())[0].decode(errors="replace").strip())
    sandbox = Path(tempfile.mkdtemp(prefix="ccb-update-"))
    prepare(sandbox)
    async with BridgeUnderTest(sandbox / "auth") as server:
        failed = await UpdateCheck(sandbox, server).run()
    if failed:
        print(f"{failed} check(s) failed. Files of this run: {sandbox}")
        return 1
    shutil.rmtree(sandbox, ignore_errors=True)
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
