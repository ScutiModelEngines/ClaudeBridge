"""How a request reaches a fake `claude` process: at once, into the running turn, queued, or on the tier Auto picks."""
import asyncio

from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import FakeProcess, settle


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
