import asyncio
import json
import os
import subprocess

import pytest

from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from src.ui.titles import is_rough, is_unnamed, short_title, written_title
from tests.ui_fakes import FakeProcess

FENCED = "```\nTask 1A: build the Docker Compose stack and the provider folders\nProject: X\n```"


def test_a_short_title_is_the_first_real_line_cut_between_words():
    assert short_title("``` Task 1A: fix it") == "Task 1A: fix it"
    assert short_title("```python\n\n- **Fix** the  bug**\nmore") == "Fix** the bug"
    assert short_title("```\n---\n") == ""
    long = short_title(FENCED)
    assert long.startswith("Task 1A: build the Docker") and long.endswith("…") and len(long) <= 60
    assert len(short_title("x" * 200)) == 60


def test_names_cut_from_a_prompt_do_not_count():
    assert is_rough("``` Task") and is_rough("Fix the…") and is_rough("x" * 77 + "...")
    assert not is_rough("Wait for it...")
    assert is_unnamed("work", "C:/a/work") and not is_unnamed("Port web UI", "C:/a/work")


def test_a_written_title_is_one_clean_line():
    assert written_title('Title: "Port web UI to Vite."\n') == "Port web UI to Vite"
    assert written_title("Style the <select> menu") == "Style the <select> menu"
    for bad in ("", "Sure!\nHere it is", "x" * 101, "API Error: 429 busy",
                "<|tool_call_start|>[Read(path='note.txt')]<|tool_call_end|>", "<tool_call>{}</tool_call>"):
        assert written_title(bad) is None


class Namer(FakeProcess):
    def __init__(self, answer):
        super().__init__()
        self.answer, self.release = answer, asyncio.Event()

    async def communicate(self, data):
        self.request = data.decode()
        await self.release.wait()
        self.returncode = 0
        return self.answer.encode(), b""


def test_a_session_is_named_at_once_then_by_the_light_tier(tmp_path):
    async def run():
        namers = []

        async def launcher(argv, env, cwd):
            if "--system-prompt" not in argv:
                return FakeProcess()
            assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1" and argv[argv.index("--model") + 1] == "haiku"
            namers.append(Namer("Build Docker Compose stack"))
            return namers[-1]

        async def named(session):
            while not namers or not hasattr(namers[-1], "request"):
                await asyncio.sleep(0)
            task = manager._sessions[session.id].naming
            return task

        manager = SessionManager(Store(tmp_path / "ui"), launcher, write_titles=True)
        first = await manager.create(str(tmp_path), "codex", "sonnet", "low", "default")
        await manager.turns.send(first.id, FENCED)
        assert first.title.startswith("Task 1A")
        task = await named(first)
        assert "Task 1A" in namers[-1].request
        namers[-1].release.set()
        await task
        assert first.title == "Build Docker Compose stack"

        # A name typed while the model writes one wins.
        second = await manager.create(str(tmp_path), "codex", "sonnet", "low", "default")
        namers.clear()
        await manager.turns.send(second.id, "do something")
        task = await named(second)
        await manager.update(second.id, title="Mine")
        namers[-1].release.set()
        await task
        assert second.title == "Mine"

        # A saved conversation without a name gets one when it is opened, from its first request.
        namers.clear()
        history = [{"type": "user", "uuid": "u1", "message": {"role": "user", "content": "old request"}}]
        third = await manager.create(str(tmp_path), "codex", "sonnet", "low", "default", resume="abc-1",
                                     history=history, title="old request", auto_title=True)
        task = await named(third)
        assert "old request" in namers[-1].request
        namers[-1].release.set()
        await task
        assert third.title == "Build Docker Compose stack"
        await manager.shutdown()

    asyncio.run(run())


@pytest.mark.skipif(os.name != "nt", reason="PowerShell list of cli.bat")
def test_the_terminal_list_applies_the_same_rules(tmp_path):
    def shown(*rows):
        chat = tmp_path / "12345678-1.jsonl"
        chat.write_text("\n".join(json.dumps(row, separators=(",", ":")) for row in rows) + "\n", encoding="utf-8")
        origin = tmp_path / "12345678-1" / "ccb-providers"
        origin.mkdir(parents=True, exist_ok=True)
        (origin / "origin").write_text("OmniRoute")
        script = (f"$null = . ./tools/pick-conversation.ps1 -Folder '{tmp_path}' -Latest; "
                  f"[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes((Get-ConversationTitle '{chat}')))")
        done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                              capture_output=True, timeout=30)
        assert not done.stderr, done.stderr
        import base64
        return base64.b64decode(done.stdout.split()[-1]).decode("utf-8")

    first = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": FENCED}]}}
    rough = {"type": "custom-title", "customTitle": "``` Task 1A: build"}
    last = {"type": "last-prompt", "lastPrompt": "yes"}
    assert shown(first, rough, last) == short_title(FENCED)
    assert shown(first, rough, {"type": "ai-title", "aiTitle": "Good name"}, last) == "Good name"
    assert shown(last) == "yes"
