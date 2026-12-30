from types import SimpleNamespace

import pytest
from tests.ui_fakes import ui_request

from src.errors import BridgeError
from src.ui.conversations.search import live_hits
from src.ui.project_profiles import Profile, resolve
from src.ui.routes.continuation_routes import ContinuationRoutes
from src.ui.session_changes import edit_events, summarize
from src.ui.sessions.comparison import ComparisonError, ComparisonRunner
from src.ui.sessions.failover import Attempt, Destination, decide


def test_visible_text_only():
    messages = [{"role": "assistant", "message_id": "a", "blocks": [
        {"type": "thinking", "text": "private"}, {"type": "text", "text": "Visible"}]}]
    assert live_hits("id", messages, "private") is None
    assert live_hits("id", messages, "visible").hits[0].message_id == "a"


def test_workspace_routes(tmp_path, monkeypatch):
    from src.ui import project_profiles
    from src.ui.routes import history_routes
    monkeypatch.setattr(project_profiles, "find", lambda identity: None)
    monkeypatch.setattr(project_profiles, "enabled_names", lambda: ())
    monkeypatch.setattr(project_profiles, "fixed_names", lambda: ())
    monkeypatch.setattr(history_routes, "searchable", lambda held: [])
    def post(path, body):
        return ui_request(tmp_path, "POST", "/web/api/" + path, json=body, headers={"x-bridge-ui": "1"})
    assert post("project-profile", {"cwd": str(tmp_path)}).json()["saved"] is False
    assert post("history/search", {"query": "testing"}).json()["results"] == []
    assert post("comparisons/preview", {"prompt": "hi", "destinations": []}).status_code == 400
    for action in ("changes", "handoff", "recovery"):
        assert ui_request(tmp_path, "GET", "/web/api/sessions/unknown/" + action).status_code == 404


def test_profile_precedence():
    p = Profile("local", "project", "codex", "sonnet", "medium", True, ("one",))
    settings = dict(default_provider="claude", default_model="default", default_effort="low")
    chosen = resolve("project", settings, {"effort": "high", "auto": False}, p)
    assert (chosen.provider, chosen.model, chosen.effort, chosen.auto) == ("codex", "sonnet", "high", False)


def test_only_confirmed_edits(tmp_path):
    entries = [{"type": "tool_use", "tool_use_id": "one", "name": "Edit",
                "input": {"file_path": str(tmp_path / "a.py"), "old_string": "a", "new_string": "b"}}]
    assert not edit_events(entries)
    entries.append({"type": "tool_result", "tool_use_id": "one"})
    assert summarize("id", str(tmp_path), {"confirmed_edits": [".env"]}, edit_events(entries))["counts"]["files"] == 1


def test_recovery_and_revision():
    session = SimpleNamespace(id="s", title="work", cwd=".", state="idle", checkpoint={"at": 2, "outcome": "interrupted"})
    routes = ContinuationRoutes({"s": session})
    assert routes._recovery_state(session)["recoverable"]
    with pytest.raises(BridgeError):
        routes._check_revision(1, session)
    session.state = "streaming"
    assert not routes._recovery_state(session)["recoverable"]


def test_comparison_rejects_unknown_destination():
    with pytest.raises(ComparisonError):
        ComparisonRunner(None)._destination({"provider": "unknown", "model": "anything"})


def test_switch_requires_known_equivalent_and_no_output():
    target = Destination("openai", "gpt-example")
    for flags in ({"uncertain": True}, {"got_output": True}, {"tool_activity": True}, {"deadline_left": 0}):
        assert not decide(True, Attempt("codex", target.model, "quota", **flags), [target], [], {}).next
    attempt = Attempt("codex", target.model, "quota")
    assert decide(True, attempt, [target], [], {}).next == target
    assert not decide(True, attempt, [target], [target], {}).next
    assert not decide(False, attempt, [target], [], {}).next
