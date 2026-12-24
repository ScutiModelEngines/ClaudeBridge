"""The turns of a session with a fake `claude` process."""
import asyncio

from src.ui.sessions.active_session import ActiveSession
from src.ui.sessions.session import Session
from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import (
    CONTEXT,
    PERMISSION,
    FakeProcess,
    settle,
)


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

        await manager.turns.send(session.id, "run it")
        assert process.stdin.lines[0]["message"]["content"] == "run it"
        try:
            await manager.turns.send(session.id, "again")
            raise AssertionError("a busy session must refuse a message")
        except ValueError:
            pass

        process.feed({"type": "system", "subtype": "init", "session_id": "c1", "cwd": str(tmp_path), "model": "m"},
                     PERMISSION)
        await settle(manager, process)
        assert manager.get(session.id).state == "waiting_permission"
        await manager.turns.answer(session.id, "r1", "allow", apply_suggestion=True)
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


def test_bypass_permissions_auto_allows_tools_and_declines_questions(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "claude", "sonnet", "medium", "bypassPermissions")
        await manager.turns.send(session.id, "run it")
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


def test_live_event_replay_keeps_run_and_tool_start_times(monkeypatch):
    from collections import deque
    from contextlib import aclosing
    from unittest.mock import Mock

    from src.ui.sessions import stream_reader

    async def run():
        manager = SessionManager(Mock(spec=Store))
        session = Session("session", "Title", ".", "codex", "sonnet", "medium",
                                 "default", "idle", 90.0, 90.0, 0.0, None)
        active = ActiveSession(session, deque())
        manager._sessions[session.id] = active
        active.mapping.turn_started_at = 100.0
        active.status("requesting")
        monkeypatch.setattr(stream_reader, "time", lambda: 107.0)
        await manager._reader.receive(active, {"type": "assistant", "message": {
            "id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": "PowerShell", "input": {}}]}})
        await manager._reader.receive(active, PERMISSION)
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

    async def run():
        manager = SessionManager(Mock(spec=Store))
        session = Session("session", "Title", ".", "omniroute", "sonnet", "medium",
                                 "default", "idle", 90.0, 90.0, 0.0, None)
        active = ActiveSession(session, deque())
        await manager._reader.receive(active, {"type": "system", "subtype": "init", "session_id": "c1", "cwd": ".",
                                        "model": "combo/standard"})
        assert (session.model, active.model_id) == ("sonnet", "combo/standard")

    asyncio.run(run())


def test_live_attachment_message_carries_attachment_blocks(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(*args):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        from src.ui.request_fields import attachment_blocks
        attachments = attachment_blocks([{"name": "a.png", "type": "image/png", "data": "eA=="},
                                    {"name": "n.md", "text": "hi"}])
        await manager.turns.send(session.id, "look", attachments)
        shown = next(event for event in manager._sessions[session.id].ring
                     if event["type"] == "message" and event["role"] == "user")
        assert shown["blocks"] == [
            {"type": "text", "text": "look\n\n[Attached: a.png, n.md]"},
            {"type": "attachment", "name": "a.png", "media_type": "image/png", "data": "eA=="},
            {"type": "attachment", "name": "n.md", "media_type": "text/plain", "text": "hi"},
        ]
        await manager.shutdown()

    asyncio.run(run())


def test_background_work_outlives_reply_and_followup_streams(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(tmp_path, "claude", "sonnet", "medium", "default")
        await manager.turns.send(session.id, "Review these changes")
        active = manager._sessions[session.id]
        try:
            await manager._reader.receive(active, {"type": "system", "subtype": "background_tasks_changed",
                                            "tasks": [{"task_id": "review"}, {"task_id": "watch", "ambient": True}]})
            await manager._reader.receive(active, {"type": "result", "subtype": "success"})
            assert manager.background_tasks(session.id) == 1
            assert session.state == "idle"
            assert [line["message"]["content"] for line in process.stdin.lines] == ["Review these changes"]

            origin = {"kind": "task-notification"}
            await manager._reader.receive(active, {"type": "system", "subtype": "background_tasks_changed", "tasks": []})
            await manager._reader.receive(active, {"type": "user", "origin": origin, "message": {"content": "Review ready"}})
            assert session.state == "streaming"
            assert manager.background_tasks(session.id) == 0
            await manager._reader.receive(active, {"type": "result", "subtype": "success", "origin": origin})
            assert session.state == "idle"
            assert [event["count"] for event in active.ring if event["type"] == "background"] == [1, 0]
        finally:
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

        await manager.turns.add(session.id, "first", None, False)  # idle: an ordinary send
        await manager.turns.add(session.id, "now", None, False)
        await manager.turns.add(session.id, "later", None, True)
        await manager.turns.add(session.id, "dropped", None, True)
        await manager.turns.add(session.id, "steered", None, True)
        await manager.turns.steer(session.id, active.queue[2]["id"])
        manager.turns.unqueue(session.id, active.queue[1]["id"])
        assert sent() == ["first", "now", "steered"] and users() == [("first", False)]

        await feed({"type": "user", "isReplay": True, "uuid": process.stdin.lines[1]["uuid"], "message": {"content": "now"}})
        assert users()[-1] == ("now", True)
        await feed({"type": "user", "isReplay": True, "uuid": process.stdin.lines[2]["uuid"], "message": {"content": "steered"}})
        assert users()[-1] == ("steered", True)
        await feed({"type": "result"})
        assert sent()[-1] == "/context"  # the queue waits for the context refresh
        await feed({"type": "result"})
        assert sent()[-1] == "later" and users()[-1] == ("later", False) and not active.queue

        await manager.turns.add(session.id, "too late", None, False)  # the turn ends before Claude reads it
        await feed({"type": "result"})
        assert session.state == "requesting" and sent()[-1] == "too late"  # no /context in between
        await feed({"type": "user", "isReplay": True, "uuid": process.stdin.lines[-1]["uuid"], "message": {"content": "too late"}})
        assert users()[-1] == ("too late", False)

        await manager.turns.add(session.id, "never", None, True)
        stopping = asyncio.create_task(manager.turns.stop(session.id))
        await feed({"type": "result"})
        await stopping
        await feed({"type": "result"})
        assert not active.queue and "never" not in sent()
        await manager.shutdown()

    asyncio.run(run())


def test_auto_picks_the_model_before_the_request_and_stop_ends_the_pick(tmp_path, monkeypatch):
    async def run():
        async def launcher(argv, env, cwd):
            return process

        async def pick(self, provider, model, text):
            if text == "slow":
                await asyncio.sleep(60)
            return "opus"

        monkeypatch.setattr("src.ui.sessions.tier_router.TierRouter.pick", pick)
        process = FakeProcess()
        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        await manager.update(session.id, auto=True)

        async def end_turn():
            process.feed({"type": "result"}, {"type": "result"})
            await settle(manager, process)

        await manager.turns.send(session.id, "design it")
        first, second = process.stdin.lines
        assert first["request"] == {"subtype": "set_model", "model": "opus"}
        assert second["message"]["content"] == "design it" and session.model == "opus" and session.auto
        await end_turn()

        await manager.update(session.id, model="opus")
        before = len(process.stdin.lines)
        await manager.turns.send(session.id, "/compact")
        assert [line["type"] for line in process.stdin.lines[before:]] == ["user"]
        await end_turn()

        sending = asyncio.create_task(manager.turns.send(session.id, "slow"))
        async with asyncio.timeout(5):
            while manager._sessions[session.id].picking is None:
                await asyncio.sleep(0.001)
            assert session.state == "requesting"
            stopping = asyncio.create_task(manager.turns.stop(session.id))
            await sending
            while process.stdin.lines[-1].get("request", {}).get("subtype") != "interrupt":
                await asyncio.sleep(0.001)
            assert process.stdin.lines[-2]["message"]["content"] == "slow"  # sent on the model it had, then stopped
            await end_turn()
            await stopping
        await manager.shutdown()

    asyncio.run(run())
