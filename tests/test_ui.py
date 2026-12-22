"""Web UI: event mapping, the session runner with a fake `claude` process, and the browser access rules."""
import asyncio
import json
import os
import re
from pathlib import Path

import httpx
import pytest

from src.app import build_app
from src.tiers import load_tiers
from src.run import log_config
from src.ui.events import active_rows, history_events, rewind_point, MapState, map_line, parse_context
from src.ui.runner import SessionManager, record_answer
from src.errors import BridgeError
from src.providers import api_providers
from src.ui.connections import clean_url, key_row
from src.ui.store import Store

CONTEXT = ("## Context Usage\n\n**Model:** gpt-6.1-terra  \n**Tokens:** 61.5k / 200k (31%)\n\n"
           "### Estimated usage by category\n\n| Category | Tokens | Percentage |\n|----------|--------|------------|\n"
           "| System prompt | 6.1k | 3.0% |\n| Messages | 17,400 | 8.7% |\n")
PERMISSION = {"type": "control_request", "request_id": "r1", "request": {
    "subtype": "can_use_tool", "tool_name": "PowerShell", "input": {"command": "echo spike"},
    "description": "Run it", "permission_suggestions": [{"type": "addRules"}]}}


def test_parse_context():
    context = parse_context(CONTEXT)
    assert (context["used"], context["window"], context["percent"]) == (61500, 200000, 31.0)
    assert context["categories"] == [{"name": "System prompt", "tokens": 6100, "percent": 3.0},
                                     {"name": "Messages", "tokens": 17400, "percent": 8.7}]
    assert parse_context("Hi! Howdy!") is None


def test_parse_context_reported_files():
    context = parse_context(CONTEXT + (
        "\n### Memory Files\n\n| Type | Path | Tokens |\n| --- | --- | --- |\n"
        "| Project | `CLAUDE.md` | 1k |\n| AutoMem | memory/MEMORY.md | 20 |\n"
        "| TeamMem | team/MEMORY.md | 10 |\n| Project | `CLAUDE.md` | 1k |\n"
        "| malformed | ignored | unknown |\n"
    ))
    assert context["instructions"] == ["CLAUDE.md"]
    assert context["memory_files"] == ["memory/MEMORY.md", "team/MEMORY.md"]
    assert "memory_files" not in parse_context(CONTEXT)


def test_map_line_tool_call_and_usage():
    state = MapState(turn_started_at=1.0, now=3.0)
    lines = [
        {"type": "stream_event", "event": {"type": "message_start", "message": {"id": "m1"}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                           "delta": {"type": "text_delta", "text": "Hi"}}},
        {"type": "stream_event", "event": {"type": "content_block_start", "index": 1,
                                           "content_block": {"type": "tool_use", "id": "t1", "name": "PowerShell"}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "index": 1,
                                           "delta": {"type": "input_json_delta", "partial_json": '{"command":'}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "index": 1,
                                           "delta": {"type": "input_json_delta", "partial_json": '"ls"}'}}},
        {"type": "stream_event", "event": {"type": "content_block_stop", "index": 1}},
        {"type": "result", "total_cost_usd": 0.25, "usage": {"input_tokens": 5, "output_tokens": 2}},
    ]
    events = [event for line in lines for event in map_line(line, state)]
    assert [event["type"] for event in events] == ["text_delta", "tool_use", "usage", "status"]
    assert events[1]["input"] == {"command": "ls"}
    assert (events[2]["cost_usd"], events[2]["last_cost_usd"], events[2]["duration_s"]) == (0.25, 0.25, 2.0)


class FakeStdin:
    def __init__(self):
        self.lines = []

    def write(self, data):
        self.lines.append(json.loads(data))

    async def drain(self):
        pass


class FakeStdout(asyncio.StreamReader):
    fed = asked = 0

    async def readline(self):
        self.asked += 1
        return await super().readline()


class FakeProcess:
    def __init__(self):
        self.stdin, self.stdout = FakeStdin(), FakeStdout()
        self.returncode, self.done = None, asyncio.Event()

    def feed(self, *objects):
        for obj in objects:
            self.stdout.fed += 1
            self.stdout.feed_data(json.dumps(obj).encode() + b"\n")

    def kill(self):
        self.returncode = -9
        self.stdout.feed_eof()
        self.done.set()

    async def wait(self):
        await self.done.wait()
        return self.returncode


async def settle(manager, process):
    """Wait until the runner has handled every fed line (it asks for the next one) and sent what was queued."""
    def busy():
        return process.stdout.asked <= process.stdout.fed or any(
            active.draining and not active.draining.done() for active in manager._sessions.values())

    async with asyncio.timeout(10):
        while busy():
            await asyncio.sleep(0.001)


def test_session_flow_with_permission_and_context(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, env, cwd))
            return process

        process = FakeProcess()
        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        argv, env, _ = launched[0]
        assert "--permission-prompt-tool" in argv and "stdio" in argv
        assert env["ANTHROPIC_BASE_URL"].startswith("http://127.0.0.1:") and env["ANTHROPIC_AUTH_TOKEN"] == "local"
        assert "ANTHROPIC_API_KEY" not in env

        await manager.send(session.id, "run it")
        assert process.stdin.lines[0]["message"]["content"] == "run it"
        try:
            await manager.send(session.id, "again")
            raise AssertionError("a busy session must refuse a message")
        except ValueError:
            pass

        process.feed({"type": "system", "subtype": "init", "session_id": "c1", "cwd": str(tmp_path), "model": "m"},
                     PERMISSION)
        await settle(manager, process)
        assert manager.get(session.id).state == "waiting_permission"
        await manager.answer(session.id, "r1", "allow", apply_suggestion=True)
        reply = process.stdin.lines[1]["response"]
        assert reply["request_id"] == "r1" and reply["response"]["behavior"] == "allow"
        assert reply["response"]["updatedInput"] == {"command": "echo spike"}
        assert reply["response"]["updatedPermissions"] == [{"type": "addRules"}]

        process.feed({"type": "result", "total_cost_usd": 0.1, "usage": {}})
        await settle(manager, process)
        assert process.stdin.lines[2]["message"]["content"] == "/context"
        process.feed({"type": "assistant", "message": {"id": "x", "content": [{"type": "text", "text": CONTEXT}]}},
                     {"type": "result", "total_cost_usd": 0.1})
        await settle(manager, process)

        events = list(manager._sessions[session.id].ring)
        kinds = [event["type"] for event in events]
        assert kinds.count("message") == 1 and "context" in kinds and kinds.count("usage") == 1
        assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
        asked = kinds.index("permission_request")
        assert (events[asked + 1]["type"], events[asked + 1]["state"]) == ("status", "waiting_permission")
        assert manager.get(session.id).state == "idle" and manager.get(session.id).claude_session_id == "c1"

        replay = manager.subscribe(session.id, events[-3]["seq"])
        assert [(await anext(replay))["seq"] for _ in range(2)] == [events[-2]["seq"], events[-1]["seq"]]
        await replay.aclose()
        await manager.shutdown()

    asyncio.run(run())


def ui_request(tmp_path, method, path, **kwargs):
    app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(run())


def test_ui_origin_and_header_rules(tmp_path):
    same = {"origin": "http://127.0.0.1:29654"}
    assert ui_request(tmp_path, "GET", "/web/api/providers", headers=same).status_code == 200
    assert ui_request(tmp_path, "GET", "/web/api/providers", headers={"origin": "http://evil.example"}).status_code == 403
    assert ui_request(tmp_path, "GET", "/health", headers=same).status_code == 403  # only /web takes an Origin
    assert ui_request(tmp_path, "POST", "/web/api/stop-all", headers=same).status_code == 403  # no X-Bridge-UI
    assert ui_request(tmp_path, "PUT", "/web/api/settings", json={"default_cwd": "Z:/missing-folder"},
                      headers={**same, "x-bridge-ui": "1"}).status_code == 400
    page = ui_request(tmp_path, "GET", "/web")
    assert page.status_code == 307 and page.headers["location"] == "/web/"


def test_web_page_is_served_and_the_former_address_redirects(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("page", encoding="utf-8")
    app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)), web_dir=web)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            return [await client.get(path) for path in ("/web/", "/web/next", "/web/next/?fake=1", "/web/missing.js")], \
                await client.get("/web/", headers={"origin": "http://evil.example"})

    (page, bare, former, missing), foreign = asyncio.run(run())
    assert page.text == "page" and missing.status_code == 404 and foreign.status_code == 403
    assert (bare.status_code, bare.headers["location"]) == (307, "/web/")
    assert (former.status_code, former.headers["location"]) == (307, "/web/?fake=1")


def test_committed_web_build_is_complete():
    web = Path(__file__).resolve().parent.parent / "web"
    index = (web / "index.html").read_text(encoding="utf-8")
    assets = re.findall(r'(?:src|href)="\./([^"]+)"', index)
    assert any(name.endswith(".js") for name in assets) and any(name.endswith(".css") for name in assets)
    assert all((web / name).is_file() for name in [*assets, "loading.html", "logo.ico"])


def test_session_file_download(tmp_path):
    from types import SimpleNamespace
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from src.ui.api import UIApi, ui_routes
    from src.ui.runner import Session

    cwd = tmp_path / "work"
    (cwd / "nested").mkdir(parents=True)
    (cwd / "output.docx").write_bytes(b"docx")
    (cwd / "nested" / "notes.txt").write_bytes(b"notes")
    (tmp_path / "secret.txt").write_bytes(b"secret")
    session = Session("s1", "t", str(cwd), "claude", "sonnet", "medium", "default", "idle", 0, 0, 0.0, None)
    manager = SimpleNamespace(get=lambda sid: session if sid == "s1" else None)
    app = Starlette(routes=ui_routes(UIApi(manager, None), tmp_path / "web"),
                    exception_handlers={BridgeError: lambda request, error: JSONResponse(error.body(), error.status)})

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            base = "/web/api/sessions/s1/file?path="
            direct = await client.get(base + "nested%2Fnotes.txt")
            sandbox = await client.get(base + "sandbox%3A%2Fmnt%2Fdata%2Foutput.docx")
            drive = await client.get(base + "sandbox%3A%2FC%3A%2Felsewhere%2Foutput.docx")
            bad = [(await client.get(base + query)).status_code for query in
                   ("..%2Fsecret.txt", "missing.docx", "")]
            missing_session = await client.get("/web/api/sessions/nope/file?path=output.docx")
        return direct, sandbox, drive, bad, missing_session

    direct, sandbox, drive, bad, missing_session = asyncio.run(run())
    assert direct.status_code == 200 and direct.content == b"notes"
    assert sandbox.status_code == 200 and sandbox.content == b"docx"
    assert "attachment" in sandbox.headers["content-disposition"] and "output.docx" in sandbox.headers["content-disposition"]
    assert drive.status_code == 200 and drive.content == b"docx"
    assert bad == [404, 404, 404] and missing_session.status_code == 404


def test_codex_window_takes_the_smallest_tier_window(tmp_path, monkeypatch):
    from src.ui.runner import codex_window
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    models = [{"slug": "gpt-a", "context_window": 400000, "effective_context_window_percent": 50},
              {"slug": "gpt-b", "context_window": 272000}]
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": models}))
    assert codex_window({"sonnet": "gpt-a", "opus": "gpt-b"}) == 200000
    assert codex_window({"sonnet": "gpt-a", "opus": "gpt-unknown"}) is None


def test_router_env_comes_from_the_script_and_errors_show_its_message(tmp_path, monkeypatch):
    from src.ui import runner
    script = tmp_path / "switch.ps1"
    monkeypatch.setattr(runner, "_SWITCH_PROVIDER", script)
    script.write_text('\'{"variables":{"ANTHROPIC_BASE_URL":"http://router","ANTHROPIC_AUTH_TOKEN":"k1",'
                      '"CLAUDE_CODE_MAX_CONTEXT_TOKENS":null}}\'', encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "must-not-leak")

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, env))
            return FakeProcess()

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        await manager.create(str(tmp_path), "freellmapi", "sonnet", "low", "plan")
        argv, env = launched[0]
        assert env["ANTHROPIC_BASE_URL"] == "http://router" and env["ANTHROPIC_AUTH_TOKEN"] == "k1"
        assert argv[argv.index("--permission-mode") + 1] == "plan"
        script.write_text('\'{"error":"FreeLLMAPI: not set up. Run setup.bat routers."}\'', encoding="utf-8")
        try:
            await manager.create(str(tmp_path), "omniroute", "sonnet", "low", "default")
            raise AssertionError("an error answer must stop the session")
        except ValueError as error:
            assert str(error) == "FreeLLMAPI: not set up. Run setup.bat routers."
        assert len(manager.list()) == 1
        await manager.shutdown()

    asyncio.run(run())


def test_reloaded_session_resumes_on_send_and_says_so(tmp_path):
    async def run():
        store = Store(tmp_path / "ui")
        await store.save_session({"id": "s1", "title": "t", "cwd": str(tmp_path), "provider": "claude",
                                  "model": "sonnet", "effort": "low", "permission_mode": "default",
                                  "state": "idle", "created": 1.0, "last_activity": 2.0, "cost_usd": 0.5,
                                  "claude_session_id": "c1",
                                  "checkpoint": {"context": {"used": 61500, "window": 200000, "percent": 31.0,
                                                             "categories": [{"name": "Messages", "tokens": 17400, "percent": 8.7}]}}})
        launched = []

        async def launcher(argv, env, cwd):
            launched.append(argv)
            return FakeProcess()

        manager = SessionManager(store, launcher)
        await manager.load()
        assert [(s.id, s.state) for s in manager.list()] == [("s1", "stopped")] and not launched
        stream = manager.subscribe("s1", None)
        context_event = await anext(stream)
        assert context_event["type"] == "context" and context_event["used"] == 61500
        assert context_event["categories"] == [{"name": "Messages", "tokens": 17400, "percent": 8.7}]
        assert (await anext(stream))["text"].startswith("Resumed session")
        await stream.aclose()
        await manager.send("s1", "hello")
        assert launched[0][launched[0].index("--resume") + 1] == "c1"
        assert manager.get("s1").state == "requesting"
        await manager.shutdown()

    asyncio.run(run())


def test_bypass_permissions_auto_allows_tools_and_declines_questions(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "claude", "sonnet", "medium", "bypassPermissions")
        await manager.send(session.id, "run it")
        process.feed(PERMISSION)
        await settle(manager, process)
        assert manager.get(session.id).state == "requesting"
        reply = process.stdin.lines[1]["response"]
        assert reply["request_id"] == "r1" and reply["response"] == {
            "behavior": "allow", "updatedInput": {"command": "echo spike"}}
        question = {**PERMISSION, "request_id": "r2", "request": {
            **PERMISSION["request"], "tool_name": "AskUserQuestion", "input": {"questions": []}}}
        process.feed(question)
        await settle(manager, process)
        assert manager.get(session.id).state == "requesting"
        reply = process.stdin.lines[2]["response"]
        assert reply["request_id"] == "r2" and reply["response"]["behavior"] == "deny"
        assert "bypass permissions" in reply["response"]["message"]
        kinds = [event["type"] for event in manager._sessions[session.id].ring]
        assert "permission_request" not in kinds
        await manager.shutdown()

    asyncio.run(run())


def test_providers_label_tiers_with_the_model_behind_them(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    (tmp_path / "routers.json").write_text(json.dumps({"omniroute": {"key": "secret", "opus": "combo/heavy"}}))
    providers = ui_request(tmp_path, "GET", "/web/api/providers").json()
    choices = [row["id"] for row in providers if row["selectable"]]
    assert choices == ["freemodels", "codex", "claude", *api_providers()]
    rows = {row["id"]: row for row in providers}
    assert rows["omniroute"]["model_labels"]["opus"] == "Heavy · combo/heavy"
    assert rows["omniroute"]["model_labels"]["haiku"] == "Light"
    assert rows["codex"]["model_labels"]["fable"].startswith("Extreme")
    assert list(rows["claude"]["models"]) == ["haiku", "sonnet", "opus", "fable"]
    assert rows["claude"]["model_labels"]["fable"].startswith("Extreme · claude-")
    assert rows["claude"]["usable"] is True and rows["omniroute"].get("usable") is None
    assert rows["codex"]["usable"] is False  # no login in tmp_path
    assert "secret" not in json.dumps(rows)


def test_test_route_checks_provider_and_model(tmp_path, monkeypatch):
    from src.ui import api, runner

    async def usable(provider):
        return provider == "claude"

    async def probe(self, provider, model):
        return model == "opus", "Answered." if model == "opus" else "No key."
    monkeypatch.setattr(api, "_usable", usable)
    monkeypatch.setattr(runner.SessionManager, "probe", probe)
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}

    def call(**body):
        return ui_request(tmp_path, "POST", "/web/api/test", json=body, headers=same).json()
    assert call(provider="claude") == {"ok": True, "message": "Claude is available."}
    assert call(provider="omniroute")["ok"] is False
    assert call(provider="omniroute", model="opus")["ok"] is True
    assert call(provider="omniroute", model="haiku") == {"ok": False, "message": "No key."}


def test_default_folder_and_folder_dialog(tmp_path, monkeypatch):
    from src.ui import api
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.setattr(api, "ROOT", tmp_path)
    (tmp_path / ".defaultfolder").write_text(str(folder), encoding="utf-8")
    assert ui_request(tmp_path, "GET", "/web/api/settings").json()["default_cwd"] == str(folder)

    async def fake_pick(start):
        return start + "/picked"
    monkeypatch.setattr(api, "pick_folder", fake_pick)
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    assert ui_request(tmp_path, "POST", "/web/api/folder", json={"start": "D:/a"}, headers=same).json() == {"path": "D:/a/picked"}


def test_history_lists_terminal_conversations_the_ui_does_not_have(tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    folder = tmp_path / "work"
    folder.mkdir()
    project = tmp_path / ".claude" / "projects" / "slug"
    project.mkdir(parents=True)
    rows = [{"type": "user", "cwd": str(folder), "message": {"content": "<command>x</command>"}},
            {"type": "user", "cwd": str(folder), "message": {"content": [{"type": "text", "text": "Fix the  bug"}]}}]
    compact = lambda items: "\n".join(json.dumps(row, separators=(",", ":")) for row in items)
    (project / "abc-1.jsonl").write_text(compact(rows + [{"type": "assistant", "message": {"model": "gpt-9"}}]))
    (project / "plain-1.jsonl").write_text(compact(rows + [{"type": "assistant", "message": {"model": "claude-opus-9"}}]))
    (project / "gone.jsonl").write_text(json.dumps({"type": "user", "cwd": str(tmp_path / "missing"),
                                                    "message": {"content": "hi"}}))
    (project / "bad.jsonl").write_text("not json")
    found = ui_request(tmp_path, "GET", "/web/api/history").json()
    assert [(row["id"], row["title"], row["cwd"]) for row in found] == [("abc-1", "Fix the bug", str(folder))]
    assert (found[0]["provider"], found[0]["model"]) == ("codex", "gpt-9")


def test_resume_uses_what_the_conversation_used_and_falls_back(tmp_path, monkeypatch):
    from pathlib import Path
    from src.ui import api
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path / "auth"))
    folder = tmp_path / "work"
    folder.mkdir()
    project = tmp_path / ".claude" / "projects" / "slug"
    project.mkdir(parents=True)
    rows = [{"type": "user", "cwd": str(folder), "permissionMode": "plan", "message": {"content": "hello"}},
            {"type": "assistant", "message": {"model": "combo/heavy"}}]
    (project / "abc-1.jsonl").write_text("\n".join(json.dumps(row) for row in rows))
    (tmp_path / "auth").mkdir()
    (tmp_path / "auth" / "routers.json").write_text(json.dumps(
        {"omniroute": {"key": "k", "url": "http://router.invalid", "opus": "combo/heavy"}}))
    assert api._resume_info("abc-1") == {"cwd": str(folder), "model": "combo/heavy", "permission_mode": "plan",
                                         "origin": None, "title": "hello", "auto_title": True}
    origin = project / "abc-1" / "ccb-providers"
    origin.mkdir(parents=True)
    (origin / "origin").write_text("OmniRoute")
    assert api._infer_provider(api._resume_info("abc-1")) == ("omniroute", "opus")
    assert api._infer_provider({"origin": "freellmapi", "model": "x"}) == ("freellmapi", None)
    with (project / "abc-1.jsonl").open("a") as file:
        file.write(chr(10) + json.dumps({"type": "ai-title", "aiTitle": "AI name"}))
        file.write(chr(10) + json.dumps({"type": "custom-title", "customTitle": "My name"}))
    assert api._history(set())[0]["title"] == "My name"
    assert api._guess_provider("combo/heavy") == ("omniroute", "opus")
    assert api._guess_provider("gpt-9") == ("codex", None)
    assert api._guess_provider("claude-opus-9") == ("claude", "opus")

    async def fields(up):
        async def usable(provider):
            return provider in up
        monkeypatch.setattr(api, "_usable", usable)
        return (await api.UIApi(None, None)._resume_fields("abc-1", {"default_provider": "codex", "default_model": "sonnet"}))[0]

    assert asyncio.run(fields({"omniroute", "codex", "claude"}))["provider"] == "omniroute"
    down = asyncio.run(fields({"codex", "claude"}))
    assert (down["provider"], down["model"], down["cwd"], down["permission_mode"]) == ("codex", "opus", str(folder), "plan")
    assert asyncio.run(fields({"claude"}))["provider"] == "claude"


def test_a_closed_session_reopens_with_its_name(tmp_path, monkeypatch):
    from pathlib import Path
    from src.ui import api
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    folder = tmp_path / "work"
    folder.mkdir()
    project = tmp_path / ".claude" / "projects" / "slug"
    project.mkdir(parents=True)
    chat = project / "abc-1.jsonl"
    chat.write_text(json.dumps({"type": "user", "cwd": str(folder), "message": {"content": "hello"}}) + "\n"
                    + json.dumps({"type": "ai-title", "aiTitle": "AI name"}))
    os.utime(chat, (1000, 1000))

    async def usable(provider):
        return True

    async def launcher(argv, env, cwd):
        return FakeProcess()

    monkeypatch.setattr(api, "_usable", usable)

    async def run():
        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        settings = {"default_provider": "claude", "default_model": "sonnet"}

        async def reopen(fork=False):
            title = (await api.UIApi(None, None)._resume_fields("abc-1", settings))[0]["title"]
            return await manager.create(str(folder), "claude", "sonnet", "low", "default", resume="abc-1",
                                        fork=fork, title=None if fork else title)

        session = await reopen()
        assert session.title == "AI name"
        await manager.update(session.id, title="My \u00e9 name")
        await manager.close(session.id)
        assert (await reopen()).title == "My \u00e9 name"
        assert chat.stat().st_mtime == 1000
        # A copy without its own id yet must not rename the original.
        copy = await reopen(fork=True)
        await manager.update(copy.id, title="Copy")
        await manager.close(copy.id)
        assert api._resume_info("abc-1")["title"] == "My \u00e9 name"
        await manager.shutdown()

    asyncio.run(run())


def test_delete_history_guards_and_recycles(tmp_path, monkeypatch):
    from pathlib import Path
    from src.ui import api
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    project = tmp_path / ".claude" / "projects" / "slug"
    project.mkdir(parents=True)
    (project / "abc-1.jsonl").write_text("{}")
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    delete = lambda name: ui_request(tmp_path, "DELETE", f"/web/api/history/{name}", headers=same).status_code
    assert delete("nope") == 404
    monkeypatch.setattr(api, "_is_open", lambda session_id: True)
    assert delete("abc-1") == 409
    monkeypatch.setattr(api, "_is_open", lambda session_id: False)
    calls = []

    class Done:
        async def wait(self):
            return 0

    async def fake_exec(*argv, **kwargs):
        calls.append(argv)
        return Done()
    monkeypatch.setattr(api.asyncio, "create_subprocess_exec", fake_exec)
    assert delete("abc-1") == 204
    assert calls[0][-1].endswith("abc-1.jsonl")


def test_auto_routing_picks_a_tier_and_falls_back_to_standard(tmp_path):
    from src.ui.runner import Session, SessionManager
    from src.ui.store import Store

    class Process:
        def __init__(self, answer):
            self.answer, self.returncode = answer, 0

        async def communicate(self, data):
            self.sent = data
            return self.answer, b""

    async def run(answer):
        async def launcher(argv, env, cwd):
            return Process(answer)
        manager = SessionManager(Store(tmp_path), launcher)
        session = Session("s", "t", str(tmp_path), "claude", "sonnet", "medium", "default", "idle", 0, 0, 0.0, None)
        return await manager._route(session, "rename this variable")

    assert asyncio.run(run(b"Opus.")) == "opus"
    assert asyncio.run(run(b"unclear")) == "sonnet"


def test_stop_bridge_leaves_the_marker_and_exits(tmp_path, monkeypatch):
    from src.ui import api
    exits = []
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(api.os, "_exit", exits.append)
    monkeypatch.setattr(api, "register_start_link", lambda port: f"claudebridge://start#{port}")  # no registry write
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    answer = ui_request(tmp_path, "POST", "/web/api/stop", headers=same)
    assert answer.json() == {"start": "claudebridge://start#29654"}
    assert (tmp_path / ".bridge.restart").is_file()


def test_bridge_lifecycle_calls_come_only_from_the_web_ui(tmp_path, monkeypatch):
    from src.ui import api
    monkeypatch.setattr(api, "ROOT", tmp_path)
    headers = {"x-bridge-ui": "1"}  # a session's curl has the header but no browser Origin
    for path in ("/web/api/restart", "/web/api/stop", "/web/api/update"):
        assert ui_request(tmp_path, "POST", path, headers=headers).status_code == 403
    assert not (tmp_path / ".bridge.restart").exists()


def test_bridge_lifecycle_waits_for_working_sessions():
    from types import SimpleNamespace
    from src.ui.api import UIApi
    busy = SimpleNamespace(list=lambda: [SimpleNamespace(state="streaming")])
    with pytest.raises(BridgeError) as error:
        UIApi(busy, None)._ensure_idle()
    assert error.value.status == 409
    idle = SimpleNamespace(list=lambda: [SimpleNamespace(state="idle")])
    UIApi(idle, None)._ensure_idle()


def test_restart_bridge_runs_the_relaunch_script_without_an_update(tmp_path, monkeypatch):
    from src.ui import api
    started = []

    async def spawn(*argv, **options):
        started.append(argv)
    monkeypatch.setattr(api, "ROOT", tmp_path)
    monkeypatch.setattr(api.os, "_exit", lambda code: None)
    monkeypatch.setattr(api.asyncio, "create_subprocess_exec", spawn)
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    assert ui_request(tmp_path, "POST", "/web/api/restart", headers=same).status_code == 204
    assert started[0][-3:] == ("-Port", "29654", "-NoUpdate")


def test_update_status_and_log(tmp_path, monkeypatch):
    from src.ui import api
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    answers = iter([(2, b"New release v9.9.9 (installed: 0.2.9)."), (0, b"Up to date (version 0.2.9)."), (1, b"Update failed: no.")])

    class Done:
        def __init__(self, code, text):
            self.returncode, self.text = code, text

        async def communicate(self):
            return self.text, b""

    async def fake_exec(*argv, **kwargs):
        assert argv[-1] == "-Check"
        return Done(*next(answers))
    monkeypatch.setattr(api.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(api, "ROOT", tmp_path)
    get = lambda path: ui_request(tmp_path, "GET", path, headers=same)
    assert get("/web/api/update").json() == {"available": True, "message": "New release v9.9.9 (installed: 0.2.9)."}
    assert get("/web/api/update").json()["available"] is False
    assert get("/web/api/update").status_code == 502
    (tmp_path / ".update.log").write_text("Updated to v9.9.9.", encoding="utf-8")
    assert get("/web/api/update/log").json() == {"log": "Updated to v9.9.9."}
    assert get("/web/api/update/log").json() == {"log": ""}


def task_call(tool_id, name, **tool_input):
    return {"type": "assistant", "message": {"id": tool_id, "content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}]}}


def task_result(tool_id, content="", *, error=False, **output):
    return {"type": "user", "tool_use_result": output, "message": {"content": [
        {"type": "tool_result", "tool_use_id": tool_id, "content": content, "is_error": error}]}}


def test_task_tools_build_the_task_list_from_confirmed_results():
    state = MapState()

    def todos(line):
        return [event["items"] for event in map_line(line, state) if event["type"] == "todos"]

    assert todos(task_call("a", "TaskCreate", subject="Read")) == []
    assert todos(task_call("b", "TaskCreate", subject="Write")) == []
    read = {"content": "Read", "status": "pending"}
    write = {"content": "Write", "status": "pending"}
    assert todos(task_result("a", task={"id": "7", "subject": "Read"})) == [[read]]
    assert todos(task_result("b", "Task #9 created successfully: Write")) == [[read, write]]
    assert todos(task_call("c", "TaskUpdate", taskId="7", status="completed")) == []
    assert todos(task_result("c", success=False)) == []
    assert state.tasks["7"] == read
    todos(task_call("denied", "TaskCreate", subject="Denied"))
    assert todos(task_result("denied", error=True)) == []
    todos(task_call("d", "TaskUpdate", taskId="7", status="completed"))
    done = {"content": "Read", "status": "completed"}
    assert todos(task_result("d", success=True)) == [[done, write]]
    todos(task_call("e", "TaskUpdate", taskId="9", status="deleted"))
    assert todos(task_result("e", success=True)) == [[done]]


def test_task_list_shows_only_the_current_request_tasks():
    def request(prompt, tool_id, subject, task_id):
        created = task_result(tool_id, task={"id": task_id, "subject": subject})
        created["toolUseResult"] = created.pop("tool_use_result")
        return [{"type": "user", "message": {"content": prompt}},
                task_call(tool_id, "TaskCreate", subject=subject), created]

    first = request("first", "a", "Old", "7")
    second = request("second", "b", "New", "9")
    events = history_events(first + second)
    shown = [event["items"] for event in events if event["type"] == "todos"]
    assert shown == [[{"content": "Old", "status": "pending"}], [],
                     [{"content": "New", "status": "pending"}]]
    state = MapState()
    history_events(first + second, state)
    assert list(state.tasks) == ["9"]


def test_usage_event_tells_when_the_turn_ran_and_on_which_model():
    from src.ui.events import MapState, map_line
    state = MapState(turn_started_at=100.0, now=0.0)
    map_line({"type": "assistant", "message": {"id": "m", "role": "assistant", "model": "gpt-x",
                                               "content": [{"type": "text", "text": "hi"}]}}, state)
    state.now = 160.0
    usage = map_line({"type": "result", "total_cost_usd": 0.1, "duration_ms": 59000}, state)[0]
    assert (usage["started_at"], usage["finished_at"], usage["model"], usage["duration_s"]) == (100.0, 160.0, "gpt-x", 59.0)


def test_live_event_replay_keeps_run_and_tool_start_times(monkeypatch):
    from collections import deque
    from contextlib import aclosing
    from unittest.mock import Mock
    from src.ui import runner

    async def run():
        manager = SessionManager(Mock(spec=Store))
        session = runner.Session("session", "Title", ".", "codex", "sonnet", "medium",
                                 "default", "idle", 90.0, 90.0, 0.0, None)
        active = runner._ActiveSession(session, deque())
        manager._sessions[session.id] = active
        active.mapping.turn_started_at = 100.0
        active.status("requesting")
        monkeypatch.setattr(runner, "time", lambda: 107.0)
        await manager._receive(active, {"type": "assistant", "message": {
            "id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "PowerShell", "input": {}}]}})
        await manager._receive(active, PERMISSION)
        last_seen = active.seq
        active.status("streaming")
        active.status("idle")

        async with aclosing(manager.subscribe(session.id, 0)) as replay:
            received = [await anext(replay) for _ in active.ring]
        assert [event["started_at"] for event in received if event["type"] == "status"] == [
            100.0, 100.0, 100.0, 100.0, None]
        assert next(event["started_at"] for event in received if event["type"] == "tool_use") == 107.0
        async with aclosing(manager.subscribe(session.id, last_seen)) as replay:
            assert [(await anext(replay))["started_at"] for _ in range(2)] == [100.0, None]

    asyncio.run(run())


def test_cli_model_id_never_replaces_the_tier():
    from collections import deque
    from unittest.mock import Mock
    from src.ui import runner

    async def run():
        manager = SessionManager(Mock(spec=Store))
        session = runner.Session("session", "Title", ".", "omniroute", "sonnet", "medium",
                                 "default", "idle", 90.0, 90.0, 0.0, None)
        active = runner._ActiveSession(session, deque())
        await manager._receive(active, {"type": "system", "subtype": "init", "session_id": "c1", "cwd": ".",
                                        "model": "combo/standard"})
        assert (session.model, active.model_id) == ("sonnet", "combo/standard")

    asyncio.run(run())


def test_web_ui_skill_discovery(tmp_path, monkeypatch):
    from src.ui.skills import discover_skills
    config = tmp_path / "config"
    def skill(root, folder, name, description, extra=""):
        path = root / folder / "SKILL.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n# Body\n", encoding="utf-8")
    skill(config / "skills", "alpha", "alpha", "Alpha skill")
    skill(config / "skills", "off-skill", "off-skill", "Off skill")
    skill(config / "skills", "hidden", "hidden", "Hidden skill", "user-invocable: false\n")
    project = tmp_path / "project"
    skill(project / ".claude" / "skills", "project-skill", "project-skill", "Project skill")
    (project / "sub").mkdir()
    (config / "settings.json").write_text(json.dumps({"skillOverrides": {"off-skill": "off"}}), encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    assert discover_skills(str(project / "sub")) == [
        {"name": "alpha", "description": "Alpha skill"},
        {"name": "project-skill", "description": "Project skill"},
    ]


def test_closing_line_with_its_models_survives_a_bridge_restart(tmp_path, monkeypatch):
    from src.ui.queries import saved_history
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    transcript = tmp_path / "config" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)
    rows = [_row("user", "u1", None, "one"), _row("assistant", "a1", "u1", "r1"),
            _row("user", "u2", "a1", "two"), _row("assistant", "a2", "u2", "r2")]
    transcript.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    async def run():
        async def launcher(*args):
            return process

        process = FakeProcess()
        async def environment(*args):
            return {}  # not the FreeRouter settings of this computer

        manager = SessionManager(Store(tmp_path / "ui"), launcher, history=saved_history)
        monkeypatch.setattr(manager, "_environment", environment)
        session = await manager.create(str(tmp_path), "freemodels", "freemodels-standard", "medium", "default")
        for turn, model in enumerate(("v/first", "v/second"), 1):
            await manager.send(session.id, f"turn {turn}")
            process.feed({"type": "system", "subtype": "init", "session_id": "c1"})
            await settle(manager, process)
            manager.freemodels_route("c1", {"source": "S", "model": model, "answered": True, "tokens_per_s": 10.0 * turn})
            process.feed({"type": "assistant", "uuid": f"a{turn}", "message": {"id": f"m{turn}", "content": [{"type": "text", "text": "r"}]}},
                         {"type": "result", "duration_ms": 1000 * turn})
            await settle(manager, process)
            process.feed({"type": "result"})  # ends the context refresh
            await settle(manager, process)
        live = [event["worked"] for event in manager._sessions[session.id].ring if event["type"] == "usage"]
        await manager.shutdown()
        return live

    live = asyncio.run(run())
    assert [[each["model"] for each in worked] for worked in live] == [["v/first"], ["v/second"]]
    done = [event["done"] for event in history_events(saved_history("c1")) if event.get("role") == "assistant"]
    assert [each["worked"] for each in done] == live and [each["duration_s"] for each in done] == [1.0, 2.0]
    assert done[0]["provider"] == "freemodels" and done[0]["finished_at"]


def test_turns_without_a_closing_line_get_one_from_the_transcript_and_freerouter(tmp_path, monkeypatch):
    from src.ui.past_turns import close_turns
    from src.ui.queries import saved_history
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    transcript = tmp_path / "config" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)

    def row(kind, uuid, parent, text, second, model=None, tokens=0):
        made = {**_row(kind, uuid, parent, text), "timestamp": f"2026-12-01T00:00:{second:02}.000Z"}
        if model:
            made["message"].update(id=uuid, model=model, usage={"output_tokens": tokens})
        return made

    rows = [row("user", "u1", None, "one", 0), row("assistant", "a1", "u1", "r1", 10, "freemodels-standard", 200),
            row("user", "u2", "a1", "two", 20), row("assistant", "a2", "u2", "r2", 30, "gpt-6.2-sol", 300),
            row("user", "u3", "a2", "<command-name>/fix</command-name>", 40), row("assistant", "a3", "u3", "r3", 41, "gpt-6.2-sol", 5),
            row("assistant", "e3", "a3", "error", 42, "<synthetic>"),
            row("user", "u4", "e3", "four", 50), row("assistant", "a4", "u4", "failed", 51, "<synthetic>")]
    transcript.write_text("".join(json.dumps(each) + "\n" for each in rows), encoding="utf-8")
    base = 1796083200  # 2026-12-01T00:00:00Z
    asked = []

    async def answers(session_id):
        asked.append(session_id)
        return [{"source": "S", "model": "v/m", "at": base + at, "tokens_per_s": rate}
                for at, rate in ((9, 40.0), (10.9, 60.0), (25, 5.0))]

    async def forgot(session_id):
        return []

    def lines(source):
        past = saved_history("c1")
        asyncio.run(close_turns(source, "c1", past))
        return [event.get("done") for event in history_events(past) if event.get("role") == "assistant"]

    routed, plain, before_error, short, unanswered = lines(answers)
    assert asked == ["c1"] and before_error is None and unanswered is None
    assert (routed["provider"], routed["duration_s"], routed["finished_at"]) == ("freemodels", 10.0, base + 10)
    assert routed["worked"] == [{"source": "S", "model": "v/m", "tokens_per_s": 50.0, "samples": 2, "min": 40.0, "max": 60.0}]
    assert plain["provider"] == "codex" and plain["worked"] == []
    assert plain["speeds"] == [{"model": "gpt-6.2-sol", "tokens_per_s": 30.0, "estimated": True}]
    assert short["speeds"][0]["tokens_per_s"] is None  # too short for an honest speed
    assert lines(forgot)[0] == routed  # saved, because FreeRouter forgets it


def test_session_title_rename_limit():
    from src.ui.api import _title
    assert _title("  A chat title  ") == "A chat title"
    assert _title("x" * 100) == "x" * 100
    for bad in ("", "   ", "x" * 101, 5):
        try:
            _title(bad)
        except BridgeError as error:
            assert error.status == 400
        else:
            raise AssertionError(bad)


def test_web_ui_has_its_flicker_guards():
    front = Path(__file__).resolve().parent.parent / "frontend"
    index, view, menu, style, loading = ((front / name).read_text(encoding="utf-8") for name in (
        "index.html", "src/app/first-view.ts", "src/ui/useMenuPosition.ts", "src/styles/style.css", "public/loading.html"))
    assert "classList.add('hydrating', 'sessions-loading')" in index and "html.hydrating .app" in index
    assert 'classList.remove("hydrating", "sessions-loading")' in view
    assert "dataset.placed" in menu and ".menu:popover-open:not([data-placed])" in style
    # The app draws every dialog and menu itself: a static copy would double its id.
    assert "<dialog" not in index and 'class="menu"' not in index
    # the loading page (a file: page) and the web UI fade into each other, so their backgrounds must be the same colour
    colours = {re.search(r"--bg:\s*(#[0-9a-f]{6})", style).group(1), re.search(r"--bg:\s*(#[0-9a-f]{6})", loading).group(1),
               re.search(r"html \{ background: (#[0-9a-f]{6})", index).group(1)}
    assert len(colours) == 1


def test_task_titles_lose_a_model_placeholder():
    state = MapState()
    block = {"id": "t1", "name": "TodoWrite", "input": {"todos": [
        {"content": "<value#851b90a7> Read the plan", "status": "pending"}, {"content": "Plain", "status": "pending"}]}}
    events = map_line({"type": "assistant", "message": {"id": "m1", "content": [dict(block, type="tool_use")]}}, state)
    todos = next(event for event in events if event["type"] == "todos")
    assert [item["content"] for item in todos["items"]] == ["Read the plan", "Plain"]


def test_saved_conversation_becomes_events():
    from src.ui.events import history_events
    rows = [
        {"type": "user", "message": {"role": "user", "content": "hello"}},
        {"type": "user", "isMeta": True, "message": {"role": "user", "content": "meta"}},
        {"type": "user", "isCompactSummary": True, "message": {"role": "user", "content": "This session is being continued"}},
        {"type": "user", "message": {"role": "user", "content": "<command-name>/x</command-name>"}},
        {"type": "assistant", "message": {"id": "m1", "role": "assistant", "content": [{"type": "text", "text": "hi"}]}},
        {"type": "assistant", "message": {"id": "m1", "role": "assistant",
         "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a"}}]}},
        {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
        {"type": "assistant", "isSidechain": True, "message": {"id": "m2", "role": "assistant", "content": [{"type": "text", "text": "x"}]}},
    ]
    events = history_events(rows)
    assert [event["type"] for event in events] == ["message", "message", "tool_use", "tool_result"]
    assert events[0]["role"] == "user" and [block["type"] for block in events[1]["blocks"]] == ["text", "tool_use"]


def test_saved_attachments_replay_as_one_request():
    rows = [
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "text", "text": "look at these"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "eA=="}},
            {"type": "text", "text": "File notes.md:\n```\nhello\n```"},
        ]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "eA=="}},
        ]}},
    ]
    shown = [event for event in history_events(rows) if event["type"] == "message"]
    assert [event["blocks"][0]["text"] for event in shown] == [
        "look at these\n\n[Attached: image.png, notes.md]",
        "[Attached: image.jpg]",
    ]
    assert shown[0]["blocks"][1:] == [
        {"type": "attachment", "name": "image.png", "media_type": "image/png", "data": "eA=="},
        {"type": "attachment", "name": "notes.md", "media_type": "text/plain", "text": "hello"},
    ]
    assert shown[1]["blocks"][1] == {"type": "attachment", "name": "image.jpg", "media_type": "image/jpeg", "data": "eA=="}


def test_live_attachment_message_carries_attachment_blocks(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(*args):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        from src.ui.api import _attachments
        attachments = _attachments([{"name": "a.png", "type": "image/png", "data": "eA=="},
                                    {"name": "n.md", "text": "hi"}])
        await manager.send(session.id, "look", attachments)
        shown = next(event for event in manager._sessions[session.id].ring
                     if event["type"] == "message" and event["role"] == "user")
        assert shown["blocks"] == [
            {"type": "text", "text": "look\n\n[Attached: a.png, n.md]"},
            {"type": "attachment", "name": "a.png", "media_type": "image/png", "data": "eA=="},
            {"type": "attachment", "name": "n.md", "media_type": "text/plain", "text": "hi"},
        ]
        await manager.shutdown()

    asyncio.run(run())


def test_attachments_become_content_blocks():
    import base64
    from src.errors import BridgeError
    from src.ui.api import _attachments
    picture = base64.b64encode(b"png").decode()
    blocks = _attachments([{"name": "a.png", "type": "image/png", "data": picture}, {"name": "n.md", "text": "hi"}])
    assert blocks[0]["block"]["source"]["media_type"] == "image/png"
    assert blocks[1]["block"]["text"] == "File n.md:\n```\nhi\n```"
    for bad in ([{"name": "x", "type": "image/svg+xml", "data": picture}], [{"name": "x", "text": "t", "evil": 1}], [{"name": "x", "text": "t"}] * 6):
        try:
            _attachments(bad)
        except BridgeError as error:
            assert error.status == 400
        else:
            raise AssertionError(bad)


def test_reloaded_session_replays_its_saved_conversation(tmp_path):
    async def run():
        store = Store(tmp_path / "ui")
        await store.save_session({"id": "s1", "title": "t", "cwd": str(tmp_path), "provider": "claude",
                                  "model": "sonnet", "effort": "low", "permission_mode": "default",
                                  "state": "idle", "created": 1.0, "last_activity": 2.0, "cost_usd": 0.5,
                                  "claude_session_id": "c1"})
        created = task_result("task-1", task={"id": "7", "subject": "Read"})
        created["toolUseResult"] = created.pop("tool_use_result")
        past = [{"type": "user", "message": {"content": "hi"}},
                task_call("task-1", "TaskCreate", subject="Read"), created]
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        loaded = []

        def read_history(claude_id):
            loaded.append(claude_id)
            return past

        manager = SessionManager(store, launcher, ring_size=2, history=read_history)
        await manager.load()
        assert loaded == []
        assert manager.get("s1").last_activity == 2.0
        stream = manager.subscribe("s1", None)
        first = await anext(stream)
        assert first["type"] == "message" and first["blocks"][0]["text"] == "hi"
        assert loaded == ["c1"]
        replay = [event async for event in _take(stream, 5)]
        assert replay[-2]["items"] == [{"content": "Read", "status": "pending"}]
        assert replay[-1]["text"] == "Resumed session."
        await stream.aclose()
        await manager.send("s1", "Finish reading")
        stream = manager.subscribe("s1", replay[-1]["seq"])
        cleared = await asyncio.wait_for(anext(stream), 1)
        assert cleared["type"] == "todos" and cleared["items"] == []
        process.feed(task_call("task-2", "TaskUpdate", taskId="7", status="completed"),
                     task_result("task-2", success=True),
                     task_call("task-3", "TaskCreate", subject="Finish"),
                     task_result("task-3", task={"id": "9", "subject": "Finish"}))
        async with asyncio.timeout(1):
            async for event in stream:
                if event["type"] == "todos":
                    assert event["items"] == [{"content": "Finish", "status": "pending"}]
                    break
        await stream.aclose()
        await manager.shutdown()

    async def _take(stream, count):
        for _ in range(count):
            try:
                yield await asyncio.wait_for(anext(stream), 1)
            except (TimeoutError, StopAsyncIteration):
                return

    asyncio.run(run())


def test_reloaded_session_keeps_restored_context_after_long_history(tmp_path):
    async def run():
        store = Store(tmp_path / "ui")
        categories = [{"name": "Messages", "tokens": 61500, "percent": 30.8}]
        await store.save_session({"id": "s1", "title": "t", "cwd": str(tmp_path), "provider": "claude",
                                  "model": "sonnet", "effort": "low", "permission_mode": "default",
                                  "state": "stopped", "created": 1.0, "last_activity": 2.0, "cost_usd": 0.5,
                                  "claude_session_id": "c1",
                                  "checkpoint": {"context": {"used": 61500, "window": 200000, "percent": 31.0,
                                                             "categories": categories}}})
        rows = [{"type": "user", "message": {"content": "one"}},
                {"type": "assistant", "message": {"id": "a1", "content": [{"type": "text", "text": "two"}]}},
                {"type": "user", "message": {"content": "three"}}]
        manager = SessionManager(store, history=lambda claude_id: rows, ring_size=2)
        await manager.load()
        stream = manager.subscribe("s1", None)
        events = []
        try:
            while not events or events[-1]["type"] != "notice":
                events.append(await asyncio.wait_for(anext(stream), 1))
        finally:
            await stream.aclose()
        assert events[0]["type"] == "context" and events[0]["used"] == 61500
        assert events[0]["categories"] == categories
        assert events[-1]["text"] == "Resumed session."
        assert sum(event["type"] == "message" for event in events) == 3
        await manager.shutdown()

    asyncio.run(run())


def test_router_conversation_gets_an_origin_record(tmp_path, monkeypatch):
    from src.ui import api, runner
    monkeypatch.setattr(runner.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(api.Path, "home", lambda: tmp_path)
    transcript = tmp_path / ".claude" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("{}\n")
    runner.mark_origin("codex", "c1")
    assert api._origin(transcript) is None
    runner.mark_origin("omniroute", "c1")
    assert api._origin(transcript) == "omniroute"


def test_a_finished_turn_leaves_unfinished_checklist_items_open():
    from src.ui.events import history_events

    def write(state):
        block = {"type": "tool_use", "id": "t1", "name": "TodoWrite", "input": {"todos": [
            {"content": "Audit", "status": "in_progress"}, {"content": "Report", "status": "pending"}]}}
        return {"type": "assistant", "message": {"id": "m1", "stop_reason": state, "content": [block]}}

    expected = [{"content": "Audit", "status": "in_progress"}, {"content": "Report", "status": "pending"}]
    for subtype in ("success", "error_during_execution"):
        state = MapState()
        assert [event["items"] for event in map_line(write(None), state) if event["type"] == "todos"] == [expected]
        events = map_line({"type": "result", "subtype": subtype}, state)
        assert not any(event["type"] == "todos" for event in events)
    assert [event["items"] for event in history_events([write("end_turn")]) if event["type"] == "todos"] == [expected]


def test_background_work_outlives_reply_and_followup_streams(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(tmp_path, "claude", "sonnet", "medium", "default")
        await manager.send(session.id, "Review these changes")
        active = manager._sessions[session.id]
        try:
            await manager._receive(active, {"type": "system", "subtype": "background_tasks_changed",
                                            "tasks": [{"task_id": "review"}, {"task_id": "watch", "ambient": True}]})
            await manager._receive(active, {"type": "result", "subtype": "success"})
            assert manager.background_tasks(session.id) == 1
            assert session.state == "idle"
            assert [line["message"]["content"] for line in process.stdin.lines] == ["Review these changes"]

            origin = {"kind": "task-notification"}
            await manager._receive(active, {"type": "system", "subtype": "background_tasks_changed", "tasks": []})
            await manager._receive(active, {"type": "user", "origin": origin, "message": {"content": "Review ready"}})
            assert session.state == "streaming"
            assert manager.background_tasks(session.id) == 0
            await manager._receive(active, {"type": "result", "subtype": "success", "origin": origin})
            assert session.state == "idle"
            assert [event["count"] for event in active.ring if event["type"] == "background"] == [1, 0]
        finally:
            await manager.shutdown()

    asyncio.run(run())


def test_sessions_do_not_inherit_the_bridge_venv(tmp_path, monkeypatch):
    from src.ui import runner

    own = str(tmp_path / ".venv" / ("Scripts" if os.name == "nt" else "bin"))
    monkeypatch.setattr(runner.sys, "prefix", str(tmp_path / ".venv"))
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / ".venv"))
    monkeypatch.setenv("PATH", os.pathsep.join([own, str(tmp_path)]))
    env = asyncio.run(runner.SessionManager._environment(None, "claude"))
    assert env["PATH"] == str(tmp_path) and "VIRTUAL_ENV" not in env


def test_router_answers_are_recorded_and_the_guard_mod_loads(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    transcript = tmp_path / ".claude" / "projects" / "p" / "abc.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("")
    folder = record_answer(None, "abc", "OmniRoute", "u1", "combo/heavy")
    assert folder == transcript.with_suffix("") / "ccb-providers"
    assert (folder / "origin").read_text() == "OmniRoute"
    assert json.loads((folder / "u1.json").read_text()) == {"provider": "OmniRoute", "model": "combo/heavy"}
    assert record_answer(None, "missing", "OmniRoute", "u2", "m") is None
    assert (Path(__file__).parents[1] / "mods" / "session-guard" / "hooks" / "register.ts").is_file()


def test_log_file_is_added_and_an_unusable_folder_is_not_fatal(tmp_path):
    config = log_config(tmp_path / "log")
    assert config["handlers"]["file"]["filename"] == str(tmp_path / "log" / "bridge.log")
    assert "file" not in config["loggers"]["uvicorn.access"]["handlers"]
    (tmp_path / "taken").write_text("")
    assert "file" not in log_config(tmp_path / "taken")["handlers"]


def test_api_key_address_rules_and_saved_window():
    assert clean_url("http://scutiserver1.local:29651/v1", plain_http=True) == "http://scutiserver1.local:29651"
    assert clean_url("https://api.example.com/anthropic/v1/") == "https://api.example.com/anthropic"
    assert clean_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    for bad in ("http://api.example.com", "https://me:pw@api.example.com", "https://api.example.com?a=1", "ftp://x"):
        with pytest.raises(BridgeError):
            clean_url(bad)
    row = key_row("minimax", {"name": "MiniMax API", "window": 1000000, "opus": "a"},
                   {"url": "https://x", "window": 5000, "key": "0f"})
    assert (row["window"], row["has_key"], row["opus"]) == (5000, True, "a")


def test_connections_save_keeps_key_only_for_the_same_address(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.providers.bridge_dir", lambda: tmp_path)

    async def scenario():
        app = build_app(tmp_path)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            url = "http://lan.local:1"
            first, second = await asyncio.gather(
                client.put("/web/api/connections/omniroute", json={"url": url, "key": "secret-fixture"}),
                client.put("/web/api/connections/freellmapi", json={"url": "http://lan.local:2", "key": "other-fixture"}),
            )
            assert first.status_code == 200 and first.json()["ready"] and "secret-fixture" not in first.text
            assert second.status_code == 200 and second.json()["ready"] and "other-fixture" not in second.text
            assert first.json()["sonnet"] == "auto/coding"
            kept = await client.put("/web/api/connections/omniroute", json={"url": url, "sonnet": "x/y"})
            assert (kept.json()["has_key"], kept.json()["sonnet"]) == (True, "x/y")
            moved = await client.put("/web/api/connections/omniroute", json={"url": "http://other.local:1"})
            assert moved.status_code == 400
            listed = await client.get("/web/api/connections")
            rows = {row["id"]: row for row in listed.json()["providers"]}
            assert rows["freellmapi"]["ready"] and rows["freellmapi"]["url"] == "http://lan.local:2"
            assert rows["omniroute"]["ready"] and rows["omniroute"]["sonnet"] == "x/y"
            assert "secret-fixture" not in listed.text and "other-fixture" not in listed.text

    asyncio.run(scenario())


def test_an_abandoned_login_kills_the_whole_process_tree(monkeypatch):
    from src.ui import connections

    class Stuck:
        pid = 4321
        returncode = None
        killed = False

        async def wait(self):
            await asyncio.sleep(60)

        def kill(self):
            self.killed = True

    class Killer:
        async def wait(self):
            return 0

    spawned = []

    async def fake_exec(*argv, **options):
        spawned.append(argv)
        return Killer()

    monkeypatch.setattr(connections, "_LOGIN_SECONDS", 0.01)
    monkeypatch.setattr(connections.os, "name", "nt")
    monkeypatch.setattr(connections.asyncio, "create_subprocess_exec", fake_exec)
    process = Stuck()
    asyncio.run(connections.Connections._end_login(process))
    assert spawned == [("taskkill", "/PID", "4321", "/T", "/F")] and process.killed


def test_api_providers_table_is_complete():
    table = api_providers()
    assert table["deepseek"]["sonnet"] == "deepseek-flash"
    assert (table["openai"]["auth"], table["anthropic"]["auth"]) == ("bridge", "api_key")
    for provider_id, entry in table.items():
        assert entry["url"].startswith("https://")
        if provider_id != "anthropic":  # Claude's own models: no tiers and no window to choose
            assert entry["window"] > 0 and all(entry[tier] for tier in ("haiku", "sonnet", "opus", "fable"))


def test_openai_and_anthropic_do_not_take_over_other_conversations(tmp_path, monkeypatch):
    from src.ui import api

    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    codex = load_tiers()["sonnet"]
    assert api._guess_provider(api._tier_models("openai")["sonnet"])[0] == "codex"
    assert api._guess_provider(codex)[0] == "codex"
    assert api._guess_provider("claude-sonnet-5-5") == ("claude", "sonnet")
    assert api._infer_provider({"origin": "anthropic", "model": "claude-haiku-5-5"}) == ("anthropic", "haiku")


def test_connections_openai_and_anthropic(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.providers.bridge_dir", lambda: tmp_path)
    asked = []
    real = httpx.AsyncClient

    def listing(request):
        asked.append(request)
        return httpx.Response(200, json={"data": [{"id": "gpt-9"}, {"id": "whisper-1"}]})

    async def scenario():
        app = build_app(tmp_path)
        monkeypatch.setattr("src.ui.connections.httpx.AsyncClient",
                            lambda **options: real(transport=httpx.MockTransport(listing)))
        async with real(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
                        headers={"X-Bridge-UI": "1"}) as client:
            refused = await client.put("/web/api/connections/openai",
                                       json={"url": "https://proxy.example", "key": "k1", "sonnet": "o9"})
            assert refused.status_code == 400
            await client.put("/web/api/connections/openai", json={"url": "https://proxy.example", "key": "k1"})
            saved = await client.put("/web/api/connections/anthropic",
                                     json={"url": "https://api.anthropic.com", "key": "k2"})
            assert (saved.json()["ready"], saved.json()["tiers"], saved.json()["window"]) == (True, True, None)
            bad = await client.put("/web/api/connections/anthropic",
                                   json={"url": "https://api.anthropic.com", "sonnet": "gpt-x"})
            assert bad.status_code == 400
            listed = await client.get("/web/api/connections/openai/models")
            assert listed.json() == {"models": ["gpt-9"]}
            await client.get("/web/api/connections/anthropic/models")

    asyncio.run(scenario())
    # The key goes to the saved address, never to the table's models_url.
    assert [str(request.url) for request in asked] == ["https://proxy.example/v1/models",
                                                       "https://api.anthropic.com/v1/models?limit=1000"]
    assert asked[0].headers["authorization"] == "Bearer k1"
    assert asked[1].headers["x-api-key"] == "k2" and "authorization" not in asked[1].headers


def _row(kind, uuid, parent, text=None):
    row = {"type": kind, "uuid": uuid, "parentUuid": parent}
    if text is not None:
        row["message"] = {"content": [{"type": "text", "text": text}]}
    return row


def test_saved_rows_follow_the_branch_after_a_rewind():
    rows = [_row("user", "u1", None, "one"), _row("assistant", "a1", "u1", "r1"), _row("attachment", "x", "a1"),
            _row("user", "u2", "x", "two"), _row("assistant", "a2", "u2", "r2"),
            _row("assistant", "a2b", "u2", "parallel"),  # a sibling without a request between stays
            _row("user", "u2again", "a1", "two"), _row("assistant", "a3", "u2again", "r3")]
    assert [row["uuid"] for row in active_rows(rows)] == ["u1", "a1", "u2again", "a3"]
    assert [row["uuid"] for row in active_rows(rows[:6])] == ["u1", "a1", "x", "u2", "a2", "a2b"]


def test_rewind_point_finds_the_request_and_the_answer_before_it():
    rows = [_row("user", "u1", None, "go"), _row("assistant", "a1", "u1", "r1"), _row("user", "u2", "a1", "go"),
            _row("assistant", "a2", "u2", "r2")]
    assert rewind_point(rows, "go", 1)[1:] == ("a1", 2)
    assert rewind_point(rows, "go", 2)[1:] == (None, 0)
    assert rewind_point(rows, "go\n\n[Attached: a.png]", 1)[1:] == ("a1", 2)
    compacted = rows[:2] + [{"type": "system", "subtype": "compact_boundary"}] + rows[2:]
    for wrong in ((compacted, "go", 1), (rows, "missing", 1)):
        with pytest.raises(ValueError):
            rewind_point(*wrong)


def test_rewind_point_resumes_after_compaction_and_refuses_requests_before_it():
    rows = [_row("user", "u1", None, "go"), _row("assistant", "a1", "u1", "r1"), _row("user", "u2", "a1", "go"),
            _row("assistant", "a2", "u2", "r2")]
    boundary = {"type": "system", "subtype": "compact_boundary", "uuid": "b1"}
    summary = {"type": "user", "uuid": "s1", "parentUuid": "b1", "isCompactSummary": True,
               "message": {"content": "summary"}}
    compacted = rows[:2] + [boundary, summary] + rows[2:]
    assert rewind_point(compacted, "go", 1)[1:] == ("s1", 4)
    with pytest.raises(ValueError, match="before the last compaction"):
        rewind_point(compacted, "go", 2)
    # An answer before the boundary must not be offered as the resume point for a request after it.
    compacted = [_row("user", "u0", None, "go"), _row("assistant", "a0", "u0", "r0"), boundary, summary,
                 _row("user", "u1", "s1", "new"), _row("assistant", "a1", "u1", "r1")]
    assert rewind_point(compacted, "new", 1)[1:] == ("s1", 4)


def test_retry_rewinds_the_conversation_and_hands_the_request_back(tmp_path):
    saved = [_row("user", "u1", None, "one"), _row("assistant", "a1", "u1", "r1"),
             _row("user", "u2", "a1", "two"), _row("assistant", "a2", "u2", "r2")]

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, FakeProcess()))
            return launched[-1][1]

        manager = SessionManager(Store(tmp_path / "ui"), launcher, history=lambda claude_id: saved)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")

        async def turn(text):
            await manager.send(session.id, text)
            launched[-1][1].feed({"type": "system", "subtype": "init", "session_id": "c1"},
                                 {"type": "assistant", "message": {"id": "m-" + text, "content": [{"type": "text", "text": "r"}]}},
                                 {"type": "result"})
            await settle(manager, launched[-1][1])
            launched[-1][1].feed({"type": "result"})  # ends the context refresh
            await settle(manager, launched[-1][1])

        await turn("one")
        await turn("two")
        ring = manager._sessions[session.id].ring
        asked = [event for event in ring if event["type"] == "message" and event["role"] == "user"]
        assert await manager.rewind(session.id, asked[1]["message_id"]) == "two"
        argv, process = launched[-1]
        assert argv[argv.index("--resume") + 1] == "c1" and argv[argv.index("--resume-session-at") + 1] == "a1"
        assert process.stdin.lines == []  # nothing is sent until the user resends
        texts = [event["blocks"][0]["text"] for event in ring if event["type"] == "message"]
        assert texts == ["one", "r"]
        assert [event["message_id"] for event in ring if event["type"] == "rewind"] == [asked[1]["message_id"]]

        await manager.send(session.id, "two edited")
        assert process.stdin.lines[0]["message"]["content"] == "two edited"
        process.feed({"type": "result"})
        await settle(manager, process)
        process.feed({"type": "result"})
        await settle(manager, process)
        assert await manager.rewind(session.id, asked[0]["message_id"]) == "one"  # nothing before it: a new conversation
        assert "--resume" not in launched[-1][0] and manager.get(session.id).claude_session_id is None
        await manager.shutdown()

    asyncio.run(run())


def test_edit_rewinds_and_sends_the_edited_request_in_its_place(tmp_path):
    saved = [_row("user", "u1", None, "one"), _row("assistant", "a1", "u1", "r1"),
             _row("user", "u2", "a1", "two"), _row("assistant", "a2", "u2", "r2")]
    attachments = [{"name": "note.txt", "block": {"type": "text", "text": "File note.txt:\n```\nhello\n```"}}]

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, FakeProcess()))
            return launched[-1][1]

        manager = SessionManager(Store(tmp_path / "ui"), launcher, history=lambda claude_id: saved)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")

        async def turn(text):
            await manager.send(session.id, text)
            launched[-1][1].feed({"type": "system", "subtype": "init", "session_id": "c1"},
                                 {"type": "assistant", "message": {"id": "m-" + text, "content": [{"type": "text", "text": "r"}]}},
                                 {"type": "result"})
            await settle(manager, launched[-1][1])
            launched[-1][1].feed({"type": "result"})
            await settle(manager, launched[-1][1])

        await turn("one")
        await turn("two")
        ring = manager._sessions[session.id].ring
        asked = [event for event in ring if event["type"] == "message" and event["role"] == "user"]
        await manager.edit(session.id, asked[1]["message_id"], "two edited", attachments)
        argv, process = launched[-1]
        assert argv[argv.index("--resume") + 1] == "c1" and argv[argv.index("--resume-session-at") + 1] == "a1"
        assert process.stdin.lines[0]["message"]["content"] == [{"type": "text", "text": "two edited"}, attachments[0]["block"]]
        user = [event for event in ring if event["type"] == "message" and event["role"] == "user"]
        assert [event["blocks"][0]["text"] for event in user] == ["one", "two edited\n\n[Attached: note.txt]"]
        assert user[-1]["blocks"][1] == {"type": "attachment", "name": "note.txt", "media_type": "text/plain", "text": "hello"}
        texts = [event["blocks"][0]["text"] for event in ring if event["type"] == "message"]
        assert texts == ["one", "r", "two edited\n\n[Attached: note.txt]"]
        assert [event["message_id"] for event in ring if event["type"] == "rewind"] == [asked[1]["message_id"]]
        await manager.shutdown()

    asyncio.run(run())


def test_rewind_and_edit_wait_until_the_run_stops(tmp_path):
    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append(FakeProcess())
            return launched[-1]

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        await manager.send(session.id, "first")
        asked = [event for event in manager._sessions[session.id].ring
                 if event["type"] == "message" and event["role"] == "user"]
        with pytest.raises(ValueError):
            await manager.rewind(session.id, asked[0]["message_id"])
        with pytest.raises(ValueError):
            await manager.edit(session.id, asked[0]["message_id"], "edited", None)
        await manager.shutdown()

    asyncio.run(run())


def test_messages_typed_during_a_turn_are_steered_or_queued(tmp_path):
    async def run():
        processes = []

        async def launcher(argv, env, cwd):
            processes.append(FakeProcess())
            return processes[-1]

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        active = manager._sessions[session.id]
        process = processes[0]

        async def feed(*objects):
            process.feed(*objects)
            await settle(manager, process)

        def sent():
            return [line["message"]["content"] for line in process.stdin.lines if "message" in line]

        def users():
            return [(event["blocks"][0]["text"], event.get("steered", False)) for event in active.ring
                    if event["type"] == "message" and event["role"] == "user"]

        await manager.add(session.id, "first", None, False)  # idle: an ordinary send
        await manager.add(session.id, "now", None, False)
        await manager.add(session.id, "later", None, True)
        await manager.add(session.id, "dropped", None, True)
        await manager.add(session.id, "steered", None, True)
        await manager.steer(session.id, active.queue[2]["id"])
        manager.unqueue(session.id, active.queue[1]["id"])
        assert sent() == ["first", "now", "steered"] and users() == [("first", False)]

        await feed({"type": "user", "isReplay": True, "uuid": process.stdin.lines[1]["uuid"], "message": {"content": "now"}})
        assert users()[-1] == ("now", True)
        await feed({"type": "user", "isReplay": True, "uuid": process.stdin.lines[2]["uuid"], "message": {"content": "steered"}})
        assert users()[-1] == ("steered", True)
        await feed({"type": "result"})
        assert sent()[-1] == "/context"  # the queue waits for the context refresh
        await feed({"type": "result"})
        assert sent()[-1] == "later" and users()[-1] == ("later", False) and not active.queue

        await manager.add(session.id, "too late", None, False)  # the turn ends before Claude reads it
        await feed({"type": "result"})
        assert session.state == "requesting" and sent()[-1] == "too late"  # no /context in between
        await feed({"type": "user", "isReplay": True, "uuid": process.stdin.lines[-1]["uuid"], "message": {"content": "too late"}})
        assert users()[-1] == ("too late", False)

        await manager.add(session.id, "never", None, True)
        stopping = asyncio.create_task(manager.stop(session.id))
        await feed({"type": "result"})
        await stopping
        await feed({"type": "result"})
        assert not active.queue and "never" not in sent()
        await manager.shutdown()

    asyncio.run(run())


def test_a_message_read_mid_turn_is_saved_history_and_cannot_be_retried():
    rows = [_row("user", "u1", None, "one"), _row("assistant", "a1", "u1", "r1"),
            {"type": "attachment", "uuid": "q", "parentUuid": "a1",
             "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "also this"}}]
    shown = [event for event in history_events(rows) if event["type"] == "message"]
    assert shown[-1]["blocks"][0]["text"] == "also this" and shown[-1]["steered"]
    with pytest.raises(ValueError):
        rewind_point(rows, "also this", 1)

def test_project_context_and_workflow_ownership(tmp_path):
    from src.ui.project import project_context
    from src.ui.workflow import add_task, check_start, task_prompt
    (tmp_path / "AGENTS.md").touch()
    repo = tmp_path / "app"
    repo.mkdir()
    (repo / ".git").mkdir()
    source = repo / "src"
    source.mkdir()
    (repo / "AGENTS.md").touch()
    project = project_context(str(source))
    assert project["git_root"] == str(repo)
    assert project["instructions"][-1] == str(repo / "AGENTS.md")
    first = add_task([], {"title": "One", "prompt": "Update", "model": "sonnet", "files": ["src/a.py"]}, str(repo))
    second = add_task([first], {"title": "Two", "prompt": "Update", "model": "opus",
                                 "files": ["src/a.py"], "depends_on": [first["id"]]}, str(repo))
    with pytest.raises(ValueError, match="prerequisite"):
        check_start([first, second], second, str(repo))
    first["status"] = "completed"
    check_start([first, second], second, str(repo))
    first["status"] = "running"
    second["depends_on"] = []
    with pytest.raises(ValueError, match="overlapping"):
        check_start([first, second], second, str(repo))
    with pytest.raises(ValueError, match="inside"):
        add_task([], {"title": "Escape", "prompt": "No", "model": "sonnet", "files": ["../outside"]}, str(repo))
    assert "Do not write or run tests" in task_prompt(first, str(repo))


def test_auto_compact_and_persistent_checkpoint(tmp_path):
    async def run():
        process = FakeProcess()
        async def launcher(*args):
            return process
        store = Store(tmp_path / "ui")
        manager = SessionManager(store, launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        await manager.update(session.id, auto_compact=70)
        await manager.send(session.id, "task")
        process.feed({"type": "result", "usage": {"input_tokens": 8, "output_tokens": 2, "cache_read_input_tokens": 4}})
        await settle(manager, process)
        assert process.stdin.lines[-1]["message"]["content"] == "/context"
        saved = (await store.sessions())[0]
        assert saved["auto_compact"] == 70
        assert saved["metrics"]["cached_tokens"] == 4
        assert saved["checkpoint"]["outcome"] == "finished"
        process.feed({"type": "assistant", "message": {"id": "x", "content": [
            {"type": "text", "text": CONTEXT.replace("61.5k / 200k (31%)", "160k / 200k (80%)")}]}},
            {"type": "result"})
        await settle(manager, process)
        assert process.stdin.lines[-1]["message"]["content"] == "/compact"
        await manager.send(session.id, "next")
        assert process.stdin.lines[-1]["message"]["content"] == "/compact"
        process.feed({"type": "system", "subtype": "compact_boundary"}, {"type": "result"})
        await settle(manager, process)
        assert process.stdin.lines[-1]["message"]["content"] == "/context"
        process.feed({"type": "assistant", "message": {"id": "y", "content": [
            {"type": "text", "text": CONTEXT.replace("61.5k / 200k (31%)", "40k / 200k (20%)")}]}},
            {"type": "result"})
        await settle(manager, process)
        assert process.stdin.lines[-1]["message"]["content"] == "next"
        saved = (await store.sessions())[0]
        assert saved["checkpoint"]["context"]["percent"] == 20.0
        await manager.shutdown()
    asyncio.run(run())

def test_context_process_exit_does_not_trap_next_prompt(tmp_path):
    async def run():
        launched = []
        async def launcher(*args):
            process = FakeProcess()
            launched.append(process)
            return process
        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        await manager.send(session.id, "first")
        launched[0].feed({"type": "result"})
        await settle(manager, launched[0])
        assert launched[0].stdin.lines[-1]["message"]["content"] == "/context"
        reader = manager._sessions[session.id].reader
        launched[0].kill()
        await reader
        await manager.send(session.id, "next")
        assert len(launched) == 2
        assert launched[1].stdin.lines[-1]["message"]["content"] == "next"
        await manager.shutdown()
    asyncio.run(run())


def test_connections_claude_saves_tier_models(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.providers.bridge_dir", lambda: tmp_path)
    monkeypatch.setattr("src.ui.connections.ROOT", tmp_path)
    monkeypatch.setattr("src.tiers.ROOT", tmp_path)
    monkeypatch.setattr("src.tiers.load_claude_tiers.__defaults__", (tmp_path, False))
    (tmp_path / "claude-models.default.json").write_text('{"sonnet": "claude-s", "opus": "claude-o"}', encoding="utf-8")

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            bad = await client.put("/web/api/connections/claude", json={"sonnet": "gpt-x"})
            good = await client.put("/web/api/connections/claude", json={"sonnet": "claude-new"})
            return bad.status_code, good.json()

    status, row = asyncio.run(scenario())
    assert status == 400
    assert (row["sonnet"], row["opus"], row["tiers"]) == ("claude-new", "claude-o", True)
    assert json.loads((tmp_path / "claude-models.json").read_text())["sonnet"] == "claude-new"


def test_model_updates_pick_newer_version_of_the_same_model():
    from src.model_updates import newer_model, updates
    assert newer_model("gpt-6.1-sol", ["gpt-6.2-sol", "gpt-6.3-terra", "gpt-6.0-sol"]) == "gpt-6.2-sol"
    assert newer_model("gpt-6.2-sol", ["gpt-6.2-sol", "gpt-6.2-terra"]) is None
    assert newer_model("claude-opus-4-5", ["claude-opus-5-5", "claude-sonnet-9-9"]) == "claude-opus-5-5"
    # A dated snapshot of the same version is not newer than the alias; a later snapshot is newer than an earlier one.
    assert newer_model("claude-sonnet-4-5", ["claude-sonnet-4-5-20250929"]) is None
    assert newer_model("claude-sonnet-4-5-20250101", ["claude-sonnet-4-5-20250929"]) == "claude-sonnet-4-5-20250929"
    from src.model_updates import newest_with, split_older
    assert split_older(["gpt-6-sol", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-5.6-terra"]) == (
        ["gpt-6.1-sol", "gpt-6.1-terra"], ["gpt-6-sol", "gpt-5.6-terra"])
    assert newest_with(["claude-opus-4-1", "claude-opus-5-5", "claude-sonnet-9-9"], "opus") == "claude-opus-5-5"
    assert updates({"haiku": "gpt-1-a", "opus": "gpt-2-b"}, ["gpt-2-a"]) == {"haiku": "gpt-2-a"}


def test_connections_updates_route_recommends_without_changing_tiers(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.providers.bridge_dir", lambda: tmp_path)
    monkeypatch.setattr("src.ui.connections.ROOT", tmp_path)
    monkeypatch.setattr("src.tiers.load_tiers.__defaults__", (tmp_path, False))
    monkeypatch.setattr("src.tiers.load_claude_tiers.__defaults__", (tmp_path, False))
    (tmp_path / "models.default.json").write_text('{"sonnet": "gpt-6.1-sol"}', encoding="utf-8")
    (tmp_path / "claude-models.default.json").write_text('{"sonnet": "claude-sonnet-5-5"}', encoding="utf-8")
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-6.1-sol", "visibility": "list"}, {"slug": "gpt-6.2-sol", "visibility": "list"}]}), encoding="utf-8")

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            codex = (await client.get("/web/api/connections/codex/updates")).json()
            claude = (await client.get("/web/api/connections/claude/updates")).json()
            return codex, claude

    codex, claude = asyncio.run(scenario())
    assert codex["updates"] == {"sonnet": "gpt-6.2-sol"}
    assert claude["checked"] is False and claude["updates"] == {}  # no Anthropic key saved
    assert claude["models"] == ["claude-sonnet-5-5"] and claude["recommended"] == {"sonnet": "claude-sonnet-5-5"}
    assert not (tmp_path / "models.json").exists()


def test_connections_updates_route_for_openai_lists_current_and_old(tmp_path, monkeypatch):
    from src.ui import connections
    monkeypatch.setattr("src.providers.bridge_dir", lambda: tmp_path)

    asked = []

    async def listing(provider_id, spec):
        asked.append(provider_id)
        return ["gpt-5.6-sol", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra"]

    monkeypatch.setattr(connections, "_provider_models", listing)

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            first = (await client.get("/web/api/connections/openai/updates")).json()
            await client.get("/web/api/connections/openai/updates")  # cached
            await client.get("/web/api/connections/openai/updates?refresh=1")  # asks again
            return first

    answer = asyncio.run(scenario())
    assert asked == ["openai", "openai"]
    assert answer["checked"] is True
    assert answer["models"][0] == "gpt-6.2-sol" and "gpt-5.6-sol" in answer["old"]
    assert answer["recommended"]["opus"] == "gpt-6.2-sol"
    assert answer["updates"]  # the shipped haiku/sonnet picks have newer versions in this list


def test_connections_updates_route_for_minimax_lists_shipped_models_unchecked(tmp_path, monkeypatch):
    monkeypatch.setattr("src.providers.bridge_dir", lambda: tmp_path)

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            return (await client.get("/web/api/connections/minimax/updates")).json()

    answer = asyncio.run(scenario())
    assert answer["checked"] is False  # MiniMax publishes no model list
    assert "MiniMax-M4" in answer["models"]


def test_freemodels_picker_lists_tiers_and_pinned_models_only():
    from types import SimpleNamespace
    from src.ui.api import UIApi

    async def models():
        return rows

    rows = [{"id": "freemodels-light", "group": 0}, {"id": "freemodels-pinned", "group": 1},
              {"id": "freemodels-other", "label": "Other", "group": 2}]
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(freemodels=SimpleNamespace(models=models))))
    response = asyncio.run(UIApi.providers(SimpleNamespace(), request))
    row = next(row for row in json.loads(response.body) if row["id"] == "freemodels")
    assert row["models"] == ["freemodels-light", "freemodels-pinned"]
    assert row["model_labels"]["freemodels-other"] == "Other"


def test_workflow_task_provider_and_effort(tmp_path):
    from src.ui.workflow import add_task
    base = {"title": "T", "prompt": "p", "model": "sonnet", "files": ["a.py"]}
    task = add_task([], {**base, "provider": "claude", "effort": "high"}, str(tmp_path))
    assert (task["provider"], task["effort"]) == ("claude", "high")
    task = add_task([], {**base, "provider": "", "effort": ""}, str(tmp_path))
    assert (task["provider"], task["effort"]) == (None, None)
    for bad in ({"provider": "nope"}, {"effort": "huge"}):
        with pytest.raises(ValueError):
            add_task([], {**base, **bad}, str(tmp_path))
