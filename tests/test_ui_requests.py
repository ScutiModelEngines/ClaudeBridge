"""How a request reaches a fake `claude` process: at once, into the running turn, queued, or on the tier Auto picks."""
import asyncio

import pytest

from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import PERMISSION, FakeProcess, settle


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
        await manager.turns.unqueue(session.id, active.queue[1]["id"])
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


def test_steering_a_message_already_in_the_turn_interrupts_once(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        active = manager._sessions[session.id]

        def interrupts():
            return sum(line.get("request", {}).get("subtype") == "interrupt" for line in process.stdin.lines)

        await manager.turns.add(session.id, "first", None, False)
        process.feed(PERMISSION)
        await settle(manager, process)
        await manager.turns.add(session.id, "now", None, False)
        item = next(iter(active.steering))
        await manager.turns.steer(session.id, item)
        await manager.turns.steer(session.id, item)
        assert interrupts() == 1 and not active.permissions
        assert [event["behavior"] for event in active.ring if event["type"] == "permission_resolved"] == ["deny"]

        process.feed({"type": "result", "subtype": "error_during_execution"})
        await settle(manager, process)
        await manager.turns.steer(session.id, item)  # the next turn is about to read it
        assert interrupts() == 1 and session.state == "requesting"
        process.feed({"type": "user", "isReplay": True, "uuid": item, "message": {"content": "now"}})
        await settle(manager, process)
        assert not active.steering and active.ring[-1]["blocks"][0]["text"] == "now"
        await manager.shutdown()

    asyncio.run(run())


def test_a_message_in_the_turn_is_taken_back_until_claude_read_it(tmp_path):
    async def run():
        process = FakeProcess()

        async def launcher(argv, env, cwd):
            return process

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        active = manager._sessions[session.id]

        async def take_back(item, cancelled, *before):
            taking = asyncio.create_task(manager.turns.unqueue(session.id, item))
            await asyncio.sleep(0)
            process.feed(*before, {"type": "control_response", "response": {
                "subtype": "success", "request_id": item, "response": {"cancelled": cancelled}}})
            await settle(manager, process)
            await taking

        async def steered(text):
            await manager.turns.add(session.id, text, None, False)
            return next(key for key, item in active.steering.items() if item["text"] == text)

        await manager.turns.add(session.id, "first", None, False)
        kept, dropped = await steered("kept"), await steered("dropped")
        await take_back(dropped, True)
        assert process.stdin.lines[-1]["request"] == {"subtype": "cancel_async_message", "message_uuid": dropped}
        assert list(active.steering) == [kept] and not active.withdrawing

        with pytest.raises(ValueError, match="already read"):
            await take_back(kept, False)
        assert list(active.steering) == [kept]

        # The turn ended before the answer: no other turn comes, so the session must not wait for one.
        await take_back(kept, True, {"type": "result"})
        assert not active.steering and not active.followup
        process.feed({"type": "result"})  # of the context refresh
        await settle(manager, process)
        assert session.state == "idle" and active.finished.is_set()
        with pytest.raises(ValueError, match="no longer waiting"):
            await manager.turns.unqueue(session.id, kept)
        await manager.shutdown()

    asyncio.run(run())


def test_auto_picks_the_model_before_the_request_and_stop_ends_the_pick(tmp_path, monkeypatch):
    async def run():
        async def launcher(argv, env, cwd):
            return process

        async def pick(self, provider, text):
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
