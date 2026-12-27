"""Sessions across a bridge restart, and the context refresh after a turn."""
import asyncio
import json

from src.ui.conversations.history_events import history_events
from src.ui.conversations.transcript import saved_history
from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import (
    CONTEXT,
    FakeProcess,
    saved_row,
    settle,
    task_call,
    task_result,
)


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
        stream = manager.feed.subscribe("s1", None)
        context_event = await anext(stream)
        assert context_event["type"] == "context" and context_event["used"] == 61500
        assert context_event["categories"] == [{"name": "Messages", "tokens": 17400, "percent": 8.7}]
        assert (await anext(stream))["text"].startswith("Resumed session")
        await stream.aclose()
        await manager.turns.send("s1", "hello")
        assert launched[0][launched[0].index("--resume") + 1] == "c1"
        assert manager.get("s1").state == "requesting"
        await manager.shutdown()

    asyncio.run(run())


def test_closing_line_with_its_models_survives_a_bridge_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    transcript = tmp_path / "config" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)
    rows = [saved_row("user", "u1", None, "one"), saved_row("assistant", "a1", "u1", "r1"),
            saved_row("user", "u2", "a1", "two"), saved_row("assistant", "a2", "u2", "r2")]
    transcript.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    async def run():
        async def launcher(*args):
            return process

        process = FakeProcess()
        async def environment(*args):
            return {}  # not the FreeRouter settings of this computer

        manager = SessionManager(Store(tmp_path / "ui"), launcher, history=saved_history)
        monkeypatch.setattr(manager._process, "_environment", environment)
        session = await manager.create(str(tmp_path), "freemodels", "freemodels-standard", "medium", "default")
        for turn, model in enumerate(("v/first", "v/second"), 1):
            await manager.turns.send(session.id, f"turn {turn}")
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
        stream = manager.feed.subscribe("s1", None)
        first = await anext(stream)
        assert first["type"] == "message" and first["blocks"][0]["text"] == "hi"
        assert loaded == ["c1"]
        replay = [event async for event in _take(stream, 5)]
        assert replay[-2]["items"] == [{"content": "Read", "status": "pending"}]
        assert replay[-1]["text"] == "Resumed session."
        await stream.aclose()
        await manager.turns.send("s1", "Finish reading")
        stream = manager.feed.subscribe("s1", replay[-1]["seq"])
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
        stream = manager.feed.subscribe("s1", None)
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


def test_a_resumed_session_adds_only_its_new_cost_and_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    transcript = tmp_path / "config" / "projects" / "p" / "c1.jsonl"
    transcript.parent.mkdir(parents=True)

    def totals(cost, tokens):
        return {"modelUsage": {"m": {"inputTokens": tokens}}, "totalCostUSD": cost, "total_cost_usd": cost}

    transcript.write_text("".join(json.dumps({"type": "cost-state", **totals(cost, tokens)}) + "\n"
                                  for cost, tokens in ((0.2, 50), (0.5, 100))), encoding="utf-8")

    async def run():
        store = Store(tmp_path / "ui")
        await store.save_session({"id": "s1", "title": "t", "cwd": str(tmp_path), "provider": "claude",
                                  "model": "sonnet", "effort": "low", "permission_mode": "default",
                                  "state": "idle", "created": 1.0, "last_activity": 2.0, "cost_usd": 0.5,
                                  "claude_session_id": "c1"})
        process = FakeProcess()

        async def launcher(*args):
            return process

        manager = SessionManager(store, launcher)
        await manager.load()
        await manager.turns.send("s1", "hello")
        process.feed({"type": "result", "usage": {"input_tokens": 10}, **totals(0.75, 130)})
        await settle(manager, process)
        assert manager.get("s1").cost_usd == 0.75
        used = next(event for event in manager._sessions["s1"].ring if event["type"] == "usage")
        assert (used["last_cost_usd"], used["tokens"]) == (0.25, 30)
        await manager.shutdown()

    asyncio.run(run())


def test_auto_compact_and_persistent_checkpoint(tmp_path):
    async def run():
        process = FakeProcess()
        async def launcher(*args):
            return process
        store = Store(tmp_path / "ui")
        manager = SessionManager(store, launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        await manager.update(session.id, auto_compact=70)
        await manager.turns.send(session.id, "task")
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
        await manager.turns.send(session.id, "next")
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
        await manager.turns.send(session.id, "first")
        launched[0].feed({"type": "result"})
        await settle(manager, launched[0])
        assert launched[0].stdin.lines[-1]["message"]["content"] == "/context"
        reader = manager._sessions[session.id].reader
        launched[0].kill()
        await reader
        await manager.turns.send(session.id, "next")
        assert len(launched) == 2
        assert launched[1].stdin.lines[-1]["message"]["content"] == "next"
        await manager.shutdown()
    asyncio.run(run())
