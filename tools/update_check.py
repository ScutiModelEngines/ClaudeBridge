"""Check what a Claude Code update broke: `uv run python -m tools.update_check`.

Runs the installed Claude Code through `claude-bridge.ps1` against the bridge on a test port, with a fake backend in
place of Codex: no plan quota, no ChatGPT login. Claude Code gets a new config folder, so your settings, hooks and
conversations stay untouched. Some of what the bridge relies on is Claude Code's wording or a temporary setting,
which an update can change without any message. The exit code is 1 when a check fails.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import socket
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn

from src import app as bridge
from src.stream_map import SUMMARY_SIGNATURE
from src.tiers import load_tiers

ROOT = Path(__file__).resolve().parent.parent
PORT = 29901  # testing block
WINDOW = 300_000  # the context window the fake model list gives every tier model
RUN_LIMIT = 120  # seconds for one run of Claude Code
OLD_RULE = "branch first"
NEW_RULE = "Commit and push on the current branch"
CREDIT = "noreply@anthropic.com"
ALLOWED, BLOCKED = "40+2", "40+3"  # the two commands of the auto mode check; both only print a number
BLOCK_REASON = "[Update Check] blocked by the fake model"


@dataclass(frozen=True)
class Request:
    """One model request: what Claude Code sent and what the bridge made of it."""
    body: dict
    payload: dict

    @property
    def is_main(self) -> bool:
        """A request of the conversation itself, which carries the tools."""
        return len(self.body.get("tools") or []) > 1

    def history_blocks(self) -> list[str]:
        """The block types of the earlier answers in the request."""
        return [block["type"] for message in self.body["messages"] if message["role"] == "assistant"
                and isinstance(message["content"], list) for block in message["content"]]


class FakeBackend:
    """Stands in for Codex. The prompt text decides what the model "does"."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        events = []
        if payload["reasoning"].get("summary"):
            events = [{"type": "response.reasoning_summary_text.delta", "summary_index": 0, "delta": "Checking"},
                      {"type": "response.output_item.done", "item": {"type": "reasoning", "encrypted_content": "X"}}]
        events.append({"type": "response.output_item.done", "item": self._item(payload)})
        events.append({"type": "response.completed", "response": {"usage": {"input_tokens": 5, "output_tokens": 5}}})
        return httpx.Response(200, content="".join(f"data: {json.dumps(event)}\n\n" for event in events).encode())

    def _item(self, payload: dict) -> dict:
        asked = json.dumps(payload["input"])
        if "<block>" in payload["instructions"]:  # auto mode asks whether an action may run
            verdict = (f"<block>yes</block><category>Update Check</category><reason>{BLOCK_REASON}</reason>"
                       if BLOCKED in asked else "<block>no</block>")
            return self._text(verdict)
        answered = any(item["type"] == "function_call_output" for item in payload["input"])
        has_bash = any(tool.get("name") == "Bash" for tool in payload.get("tools") or [])
        for marker, number in (("CHECK-ALLOW", ALLOWED), ("CHECK-BLOCK", BLOCKED)):
            if marker in asked and has_bash and not answered:
                return {"type": "function_call", "call_id": "call_check", "name": "Bash",
                        "arguments": json.dumps({"command": f"node -p {number}", "description": "Print a number"})}
        return self._text("DONE")

    @staticmethod
    def _text(text: str) -> dict:
        return {"type": "message", "content": [{"type": "output_text", "text": text}]}


class BridgeUnderTest:
    """The real bridge on the test port, recording the requests it gets."""

    def __init__(self, auth_dir: Path) -> None:
        self.requests: list[Request] = []
        self.paths: list[str] = []
        original = bridge.to_codex

        def record(body, *args):
            payload, names = original(body, *args)
            self.requests.append(Request(body, payload))
            return payload, names

        bridge.to_codex = record
        self._app = bridge.build_app(auth_dir, httpx.MockTransport(FakeBackend()))
        # "asgi3": uvicorn does not recognize a bound method by itself.
        self._server = uvicorn.Server(uvicorn.Config(self._serve, host="127.0.0.1", port=PORT, interface="asgi3",
                                                     log_level="critical"))
        self._task: asyncio.Task | None = None

    async def _serve(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            self.paths.append(scope["path"])
        await self._app(scope, receive, send)

    async def __aenter__(self) -> "BridgeUnderTest":
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", PORT)) == 0:
                raise SystemExit(f"Port {PORT} is taken. The check needs it.")
        self._task = asyncio.create_task(self._server.serve())
        while not self._server.started:
            if self._task.done():
                self._task.result()
                raise SystemExit("The test bridge did not start.")
            await asyncio.sleep(0.05)
        return self

    async def __aexit__(self, *error) -> None:
        self._server.should_exit = True
        await self._task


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


def prepare(sandbox: Path) -> None:
    """A login file with made-up tokens and a model list with a known window."""
    auth = sandbox / "auth"
    auth.mkdir()
    claims = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600}).encode()).decode().rstrip("=")
    (auth / "auth.json").write_text(json.dumps({"tokens": {
        "access_token": f"h.{claims}.s", "refresh_token": "fake", "account_id": "fake"}}), encoding="utf-8")
    models = [{"slug": slug, "context_window": WINDOW, "effective_context_window_percent": 100}
              for slug in sorted(set(load_tiers().values()))]
    (auth / "models_cache.json").write_text(json.dumps({"models": models}), encoding="utf-8")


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
