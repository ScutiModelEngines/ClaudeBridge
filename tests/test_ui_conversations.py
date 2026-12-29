"""Saved conversations: their rows, records and names."""
import asyncio
import json
import os
import shutil
from pathlib import Path

from src.ui.conversations.history_events import history_events
from src.ui.conversations.recent import recent_conversations
from src.ui.conversations.records import mark_origin, origin_of, record_answer
from src.ui.conversations.transcript import resume_info, saved_history
from src.ui.providers.provider_models import guess_provider, infer_provider
from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import (
    FakeProcess,
    saved_row,
    ui_request,
)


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

    from src.ui.api import UIApi
    from src.ui.routes import session_routes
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
    assert resume_info("abc-1") == {"cwd": str(folder), "model": "combo/heavy", "permission_mode": "plan",
                                         "origin": None, "title": "hello", "auto_title": True}
    origin = project / "abc-1" / "ccb-providers"
    origin.mkdir(parents=True)
    (origin / "origin").write_text("OmniRoute")
    # A retired router's chat goes on at the same tier of FreeRouter.
    assert infer_provider(resume_info("abc-1")) == ("freemodels", "freemodels-heavy")
    assert infer_provider({"origin": "freellmapi", "model": "x"}) == ("freemodels", "freemodels-standard")
    with (project / "abc-1.jsonl").open("a") as file:
        file.write(chr(10) + json.dumps({"type": "ai-title", "aiTitle": "AI name"}))
        file.write(chr(10) + json.dumps({"type": "custom-title", "customTitle": "My name"}))
    assert recent_conversations(set())[0]["title"] == "My name"
    for number in range(40):
        (project / f"more-{number}.jsonl").write_bytes((project / "abc-1.jsonl").read_bytes())
        shutil.copytree(project / "abc-1", project / f"more-{number}")
    assert len(recent_conversations(set())) == 41  # "Select all" must reach every one
    assert guess_provider("deepseek-flash")[0] == "deepseek"
    assert guess_provider("gpt-9") == ("codex", None)
    assert guess_provider("claude-opus-9") == ("claude", "opus")

    async def fields(up):
        async def usable(provider):
            return provider in up
        monkeypatch.setattr(session_routes, "usable", usable)
        return (await UIApi(None, None).sessions._resume_fields("abc-1", {"default_provider": "codex", "default_model": "sonnet"}))[0]

    old = asyncio.run(fields({"codex", "claude"}))
    assert (old["provider"], old["model"], old["cwd"]) == ("freemodels", "freemodels-heavy", str(folder))
    (origin / "origin").write_text("DeepSeek API")
    (tmp_path / "auth" / "routers.json").write_text(json.dumps({"deepseek": {"opus": "combo/heavy"}}))
    assert asyncio.run(fields({"deepseek", "codex", "claude"}))["provider"] == "deepseek"
    down = asyncio.run(fields({"codex", "claude"}))
    assert (down["provider"], down["model"], down["cwd"], down["permission_mode"]) == ("codex", "opus", str(folder), "plan")
    assert asyncio.run(fields({"claude"}))["provider"] == "claude"


def test_a_closed_session_reopens_with_its_name(tmp_path, monkeypatch):
    from pathlib import Path

    from src.ui.api import UIApi
    from src.ui.routes import session_routes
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

    monkeypatch.setattr(session_routes, "usable", usable)

    async def run():
        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        settings = {"default_provider": "claude", "default_model": "sonnet"}

        async def reopen(fork=False):
            title = (await UIApi(None, None).sessions._resume_fields("abc-1", settings))[0]["title"]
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
        assert resume_info("abc-1")["title"] == "My \u00e9 name"
        await manager.shutdown()

    asyncio.run(run())


def test_delete_history_guards_and_recycles(tmp_path, monkeypatch):
    from pathlib import Path

    from src.ui.routes import history_routes
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    project = tmp_path / ".claude" / "projects" / "slug"
    project.mkdir(parents=True)
    (project / "abc-1.jsonl").write_text("{}")
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    delete = lambda name: ui_request(tmp_path, "DELETE", f"/web/api/history/{name}", headers=same).status_code
    assert delete("nope") == 404
    monkeypatch.setattr(history_routes, "is_open", lambda session_id: True)
    assert delete("abc-1") == 409
    monkeypatch.setattr(history_routes, "is_open", lambda session_id: False)
    calls = []

    class Done:
        async def wait(self):
            return 0

    async def fake_exec(*argv, **kwargs):
        calls.append(argv)
        return Done()
    monkeypatch.setattr(history_routes.asyncio, "create_subprocess_exec", fake_exec)
    assert delete("abc-1") == 204
    assert calls[0][-1].endswith("abc-1.jsonl")


def test_saved_conversation_becomes_events():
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


def test_router_conversation_gets_an_origin_record(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    transcript = tmp_path / ".claude" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("{}\n")
    mark_origin("codex", "c1")
    assert origin_of(transcript) is None
    mark_origin("deepseek", "c1")
    assert origin_of(transcript) == "deepseek"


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


def test_turns_without_a_closing_line_get_one_from_the_transcript_and_freerouter(tmp_path, monkeypatch):
    from src.ui.past_turns import close_turns
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    transcript = tmp_path / "config" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)

    def row(kind, uuid, parent, text, second, model=None, tokens=0):
        made = {**saved_row(kind, uuid, parent, text), "timestamp": f"2026-12-01T00:00:{second:02}.000Z"}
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
    assert (routed["tokens"], plain["tokens"], plain["tokens_output"]) == (200, 300, 300)
    assert plain["speeds"] == [{"model": "gpt-6.2-sol", "tokens_per_s": 30.0, "estimated": True, "output_tokens": 300}]
    assert short["speeds"][0]["tokens_per_s"] is None  # too short for an honest speed
    assert lines(forgot)[0] == routed  # saved, because FreeRouter forgets it


def test_open_chats_and_defaults_of_a_retired_router_move_to_freerouter(tmp_path):
    from src.ui.providers.provider_ids import in_use
    from src.ui.sessions.session_restorer import _saved_session

    entry = {"id": "s", "title": "t", "cwd": ".", "provider": "omniroute", "model": "haiku", "effort": "medium",
             "permission_mode": "default", "state": "idle", "created": 1.0, "last_activity": 1.0, "cost_usd": 0.0,
             "claude_session_id": None, "auto": True}
    session = _saved_session(entry)
    assert (session.provider, session.model, session.auto) == ("freemodels", "freemodels-light", True)
    assert in_use("codex", "sonnet") == ("codex", "sonnet")
