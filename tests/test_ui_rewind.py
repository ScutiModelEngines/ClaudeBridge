"""Going back to an earlier request."""
import asyncio

import pytest

from src.ui.conversations.history_events import history_events
from src.ui.conversations.saved_rows import active_rows, rewind_point
from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import (
    FakeProcess,
    saved_row,
    settle,
)


def test_saved_rows_follow_the_branch_after_a_rewind():
    rows = [saved_row("user", "u1", None, "one"), saved_row("assistant", "a1", "u1", "r1"), saved_row("attachment", "x", "a1"),
            saved_row("user", "u2", "x", "two"), saved_row("assistant", "a2", "u2", "r2"),
            saved_row("assistant", "a2b", "u2", "parallel"),  # a sibling without a request between stays
            saved_row("user", "u2again", "a1", "two"), saved_row("assistant", "a3", "u2again", "r3")]
    assert [row["uuid"] for row in active_rows(rows)] == ["u1", "a1", "u2again", "a3"]
    assert [row["uuid"] for row in active_rows(rows[:6])] == ["u1", "a1", "x", "u2", "a2", "a2b"]


def test_rewind_point_finds_the_request_and_the_answer_before_it():
    rows = [saved_row("user", "u1", None, "go"), saved_row("assistant", "a1", "u1", "r1"), saved_row("user", "u2", "a1", "go"),
            saved_row("assistant", "a2", "u2", "r2")]
    assert rewind_point(rows, "go", 1)[1:] == ("a1", 2)
    assert rewind_point(rows, "go", 2)[1:] == (None, 0)
    assert rewind_point(rows, "go\n\n[Attached: a.png]", 1)[1:] == ("a1", 2)
    compacted = rows[:2] + [{"type": "system", "subtype": "compact_boundary"}] + rows[2:]
    for wrong in ((compacted, "go", 1), (rows, "missing", 1)):
        with pytest.raises(ValueError):
            rewind_point(*wrong)


def test_rewind_point_resumes_after_compaction_and_refuses_requests_before_it():
    rows = [saved_row("user", "u1", None, "go"), saved_row("assistant", "a1", "u1", "r1"), saved_row("user", "u2", "a1", "go"),
            saved_row("assistant", "a2", "u2", "r2")]
    boundary = {"type": "system", "subtype": "compact_boundary", "uuid": "b1"}
    summary = {"type": "user", "uuid": "s1", "parentUuid": "b1", "isCompactSummary": True,
               "message": {"content": "summary"}}
    compacted = rows[:2] + [boundary, summary] + rows[2:]
    assert rewind_point(compacted, "go", 1)[1:] == ("s1", 4)
    with pytest.raises(ValueError, match="before the last compaction"):
        rewind_point(compacted, "go", 2)
    # An answer before the boundary must not be offered as the resume point for a request after it.
    compacted = [saved_row("user", "u0", None, "go"), saved_row("assistant", "a0", "u0", "r0"), boundary, summary,
                 saved_row("user", "u1", "s1", "new"), saved_row("assistant", "a1", "u1", "r1")]
    assert rewind_point(compacted, "new", 1)[1:] == ("s1", 4)


def test_retry_rewinds_the_conversation_and_hands_the_request_back(tmp_path):
    saved = [saved_row("user", "u1", None, "one"), saved_row("assistant", "a1", "u1", "r1"),
             saved_row("user", "u2", "a1", "two"), saved_row("assistant", "a2", "u2", "r2")]

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, FakeProcess()))
            return launched[-1][1]

        manager = SessionManager(Store(tmp_path / "ui"), launcher, history=lambda claude_id: saved)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")

        async def turn(text):
            await manager.turns.send(session.id, text)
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
        assert await manager.rewinder.rewind(session.id, asked[1]["message_id"]) == "two"
        argv, process = launched[-1]
        assert argv[argv.index("--resume") + 1] == "c1" and argv[argv.index("--resume-session-at") + 1] == "a1"
        assert process.stdin.lines == []  # nothing is sent until the user resends
        texts = [event["blocks"][0]["text"] for event in ring if event["type"] == "message"]
        assert texts == ["one", "r"]
        assert [event["message_id"] for event in ring if event["type"] == "rewind"] == [asked[1]["message_id"]]

        await manager.turns.send(session.id, "two edited")
        assert process.stdin.lines[0]["message"]["content"] == "two edited"
        process.feed({"type": "result"})
        await settle(manager, process)
        process.feed({"type": "result"})
        await settle(manager, process)
        assert await manager.rewinder.rewind(session.id, asked[0]["message_id"]) == "one"  # nothing before it: a new conversation
        assert "--resume" not in launched[-1][0] and manager.get(session.id).claude_session_id is None
        await manager.shutdown()

    asyncio.run(run())


def test_edit_rewinds_and_sends_the_edited_request_in_its_place(tmp_path):
    saved = [saved_row("user", "u1", None, "one"), saved_row("assistant", "a1", "u1", "r1"),
             saved_row("user", "u2", "a1", "two"), saved_row("assistant", "a2", "u2", "r2")]
    attachments = [{"name": "note.txt", "block": {"type": "text", "text": "File note.txt:\n```\nhello\n```"}}]

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, FakeProcess()))
            return launched[-1][1]

        manager = SessionManager(Store(tmp_path / "ui"), launcher, history=lambda claude_id: saved)
        session = await manager.create(str(tmp_path), "codex", "sonnet", "medium", "default")

        async def turn(text):
            await manager.turns.send(session.id, text)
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
        await manager.rewinder.edit(session.id, asked[1]["message_id"], "two edited", attachments)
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
        await manager.turns.send(session.id, "first")
        asked = [event for event in manager._sessions[session.id].ring
                 if event["type"] == "message" and event["role"] == "user"]
        with pytest.raises(ValueError):
            await manager.rewinder.rewind(session.id, asked[0]["message_id"])
        with pytest.raises(ValueError):
            await manager.rewinder.edit(session.id, asked[0]["message_id"], "edited", None)
        await manager.shutdown()

    asyncio.run(run())


def test_a_message_read_mid_turn_is_saved_history_and_cannot_be_retried():
    rows = [saved_row("user", "u1", None, "one"), saved_row("assistant", "a1", "u1", "r1"),
            {"type": "attachment", "uuid": "q", "parentUuid": "a1",
             "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "also this"}}]
    shown = [event for event in history_events(rows) if event["type"] == "message"]
    assert shown[-1]["blocks"][0]["text"] == "also this" and shown[-1]["steered"]
    with pytest.raises(ValueError):
        rewind_point(rows, "also this", 1)
