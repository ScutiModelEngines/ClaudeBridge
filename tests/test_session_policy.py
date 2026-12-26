import asyncio
import json
from unittest.mock import patch

from src.ui.checkpoint import begin_checkpoint, checkpoint_event, finish_checkpoint
from src.ui.session_policy import compact_due, session_prompt
from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tools.session_control import native_event, transcript_path, workflow_request
from tests.ui_fakes import FakeProcess


def test_shared_policy(tmp_path):
    checkpoint, candidates = {}, {}
    begin_checkpoint(checkpoint, 1)
    checkpoint_event(checkpoint, candidates, str(tmp_path), {
        "type": "tool_use", "tool_use_id": "x", "name": "Edit", "input": {"file_path": "a.py"}})
    assert checkpoint_event(checkpoint, candidates, str(tmp_path), {
        "type": "tool_result", "tool_use_id": "x", "is_error": False})
    assert checkpoint["confirmed_edits"] == ["a.py"]
    finish_checkpoint(checkpoint, 2, "finished", "one")
    assert checkpoint["outcome"] == "finished"
    assert compact_due(85, 85, 100, None)
    assert not compact_due(85, 100, 100, 90)
    assert not compact_due(85, 100, 100, None, busy=True)
    assert "Session working directory" in session_prompt(str(tmp_path))


def test_subagent_hint_only_on_freerouter(tmp_path):
    from src.ui.session_policy import SUBAGENT_HINT
    assert SUBAGENT_HINT in session_prompt(str(tmp_path), provider="freemodels")
    assert SUBAGENT_HINT not in session_prompt(str(tmp_path), provider="codex")
    assert SUBAGENT_HINT not in session_prompt(str(tmp_path))


def test_native_checkpoint_and_threshold(tmp_path):
    path = tmp_path / "project" / "safe-id.jsonl"
    path.parent.mkdir()
    path.write_text("", encoding="utf-8")
    assert transcript_path(str(path), tmp_path) == path
    cwd = str(tmp_path)
    started = native_event(path, cwd, {"action": "start", "context": {"used": 800, "window": 1000}, "chars": 200}, 10)
    assert started["checkpoint"]["outcome"] == "in_progress"
    assert started["predicted_percent"] == 85
    finished = native_event(path, cwd, {"action": "finish", "context": {"used": 900, "window": 1000}}, 20)
    assert finished["compact_due"]
    assert not native_event(path, cwd, {"action": "finish"}, 30)["compact_due"]
    assert native_event(path, cwd, {"action": "threshold", "threshold": 35}, 34)["auto_compact"] == 35
    assert native_event(path, cwd, {"action": "threshold", "threshold": 0}, 35)["auto_compact"] == 0
    assert not native_event(path, cwd, {"action": "finish"}, 100)["compact_due"]
    assert json.loads((path.with_suffix("") / "ccb-session.json").read_text())["checkpoint"]["outcome"] == "finished"


def test_native_workflow_adapter():
    with patch("tools.session_control.http.client.HTTPConnection") as connection:
        reply = connection.return_value.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b'[]'
        assert workflow_request("safe-id", {"action": "list", "provider": "freemodels"}, 29654) == []
        connection.assert_called_once_with("127.0.0.1", 29654, timeout=25)
        request = connection.return_value.request.call_args.args
        assert request[:2] == ("POST", "/web/api/terminal/safe-id/workflow")
        assert request[3]["X-Bridge-UI"] == "1"

def test_conversation_state_is_shared(tmp_path):
    from src.ui.conversations.conversation_files import conversation_state, mirror_conversation_state
    path = tmp_path / "conversation.jsonl"
    path.write_text("", encoding="utf-8")
    mirror_conversation_state(path, {"outcome": "finished", "confirmed_edits": ["a.py"]}, 70)
    native = native_event(path, str(tmp_path), {"action": "health"}, 10)
    assert native["auto_compact"] == 70
    assert native["checkpoint"]["confirmed_edits"] == ["a.py"]
    native_event(path, str(tmp_path), {"action": "threshold", "threshold": 90}, 20)
    assert conversation_state(path)["auto_compact"] == 90
    native_event(path, str(tmp_path), {"action": "finish", "aborted": True}, 30)
    assert conversation_state(path)["checkpoint"]["outcome"] == "interrupted"


def test_move_conversation_follows_the_new_folder(tmp_path):
    from src.ui.conversations.conversation_files import conversation_path, move_conversation
    old = tmp_path / "D--old"
    (old / "abc-1").mkdir(parents=True)
    (old / "abc-1.jsonl").write_text("{}")
    (old / "abc-1" / "ccb-session.json").write_text("{}")
    move_conversation("abc-1", "D:\\new dir", tmp_path)
    moved = conversation_path("abc-1", tmp_path)
    assert moved == tmp_path / "D--new-dir" / "abc-1.jsonl"
    assert (moved.with_suffix("") / "ccb-session.json").is_file() and not old.joinpath("abc-1.jsonl").exists()
    move_conversation("missing", "D:\\x", tmp_path)


def test_created_session_carries_parent_id(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-leak")

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, env, cwd))
            return FakeProcess()

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        parent = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        child = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default",
                                     parent_id=parent.id)
        plain = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")
        assert child.parent_id == parent.id
        assert parent.parent_id is None
        assert plain.parent_id is None
        await manager.shutdown()

    asyncio.run(run())