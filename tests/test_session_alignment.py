"""Offline adapter integration: immediate coroutines and fake manager, no sockets or model calls."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from src.mcp_servers import catalog
from src.ui.api import UIApi
from src.ui.session_policy import live_health
from tools.session_control import native_event


def immediate(coro):
    """These mocked async interfaces never suspend; no Windows socketpair is required."""
    try:
        coro.send(None)
    except StopIteration as stop:
        return stop.value
    finally:
        coro.close()
    raise AssertionError("Unexpected suspension in offline adapter")


def test_live_native_and_web_checkpoint(tmp_path):
    from src.ui.session_policy import checkpoint_event
    path = tmp_path / "native.jsonl"
    path.touch()
    cwd = str(tmp_path)
    start = {"type": "tool_use", "name": "Edit", "tool_use_id": "a", "input": {"file_path": "a.py"}}
    result = {"type": "tool_result", "tool_use_id": "a", "is_error": False}
    native_event(path, cwd, {"action": "start"}, 1)
    native = native_event(path, cwd, {"action": "tool", "event": start}, 2)
    assert native["health"]["active_tools"][0]["name"] == "Edit"
    web, candidates = {}, {}
    checkpoint_event(web, candidates, cwd, start, 2)
    assert live_health(web, 125)["active_tools"][0]["long_running"]
    assert native["checkpoint"]["active_tools"] == web["active_tools"]
    native = native_event(path, cwd, {"action": "tool", "event": result}, 130)
    checkpoint_event(web, candidates, cwd, result, 130)
    assert native["checkpoint"]["confirmed_edits"] == web["confirmed_edits"] == ["a.py"]
    assert native["health"]["active_tools"] == []
    assert native["health"]["last_tool"] == web["last_tool"]


def test_terminal_and_web_delegate_permissions(tmp_path):
    parent = SimpleNamespace(id="web-tab", claude_session_id="conversation", cwd=str(tmp_path),
                             provider="omniroute", effort="medium", permission_mode="default")
    child = SimpleNamespace(id="child", claude_session_id="child-conversation", state="waiting_permission")
    task = {"id": "task", "session_id": "child", "title": "Fixture", "status": "running"}
    requests = [{"request_id": "r1", "name": "Read", "input": {"file_path": "fixture.txt"}}]
    answers = []

    class Store:
        async def workflow(self, key): return [task] if key == "terminal-conversation" else []

    class Manager:
        @property
        def turns(self): return self
        def get(self, key): return {"web-tab": parent, "child": child}.get(key)
        def list(self): return [parent, child]
        def pending_permissions(self, key): return list(requests)
        async def answer(self, key, request_id, behavior, message=None, apply_suggestion=False):
            if not requests or requests[0]["request_id"] != request_id:
                raise KeyError(request_id)
            answers.append((key, request_id, behavior, apply_suggestion))
            requests.clear()

    api = UIApi(Manager(), Store()).workflow
    terminal = SimpleNamespace(path_params={"id": "conversation"}, body={"action": "permissions", "task_id": "task", "provider": "omniroute"})
    web = SimpleNamespace(path_params={"id": "web-tab"}, body={"action": "permission", "task_id": "task", "request_id": "r1", "behavior": "allow"})

    async def body(request, allowed):
        assert set(request.body) <= allowed
        return dict(request.body)

    async def thread(fn, *args):
        return fn(*args)

    async def cwd(value):
        return value

    with patch.multiple("src.ui.routes.workflow_routes", json_body=body, folder_field=cwd), patch("src.ui.routes.workflow_routes.asyncio.to_thread", thread), patch("src.ui.routes.workflow_routes.resume_info", return_value={"cwd": str(tmp_path)}):
        assert json.loads(immediate(api.terminal_workflow(terminal)).body)["requests"] == requests
        assert json.loads(immediate(api.workflow_change(web)).body) == {"requests": []}
        assert answers == [("child", "r1", "allow", False)]
        requests.append({"request_id": "r2", "name": "Bash", "input": {}})
        terminal.body.update(action="permission", request_id="r2", behavior="deny")
        assert json.loads(immediate(api.terminal_workflow(terminal)).body) == {"requests": []}
        assert answers[-1] == ("child", "r2", "deny", False)


def test_actual_builtin_descriptor_estimates():
    async def thread(fn, *args):
        return fn(*args)

    with patch.object(catalog, "states", return_value=[{"id": s.id} for s in catalog.SERVERS]), patch.object(catalog.asyncio, "to_thread", thread):
        rows = immediate(catalog.states_with_descriptors())
    assert len(rows) == len(catalog.SERVERS)
    assert all(row["descriptor_tokens"] > 0 and row["descriptors"] for row in rows)
    assert catalog.descriptor_size("large", {"description": "a" * 5000})["large"]

def test_generated_native_mcp_deadlines(tmp_path):
    from src.ui.session_policy import RUNTIME_DEFAULTS
    assert RUNTIME_DEFAULTS["MCP_TOOL_TIMEOUT"] == "300000"
    with patch.object(catalog, "bridge_dir", return_value=tmp_path):
        catalog._write_mcp_config("omniroute", list(catalog.SERVERS), [])
    entries = json.loads((tmp_path / "mcp-omniroute.json").read_text())["mcpServers"]
    assert entries["claudebridge-search"]["timeout"] == 90000
    assert entries["claudebridge-video"]["timeout"] == 630000
