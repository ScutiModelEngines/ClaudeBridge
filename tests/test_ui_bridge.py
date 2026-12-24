"""Stop, restart and update of the bridge."""
import pytest

from src.errors import BridgeError
from src.run import log_config
from tests.ui_fakes import ui_request


def test_stop_bridge_leaves_the_marker_and_exits(tmp_path, monkeypatch):
    from src.ui.routes import bridge_routes
    exits = []
    monkeypatch.setattr(bridge_routes, "ROOT", tmp_path)
    monkeypatch.setattr(bridge_routes.os, "_exit", exits.append)
    monkeypatch.setattr(bridge_routes, "register_start_link", lambda port: f"claudebridge://start#{port}")  # no registry write
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    answer = ui_request(tmp_path, "POST", "/web/api/stop", headers=same)
    assert answer.json() == {"start": "claudebridge://start#29654"}
    assert (tmp_path / ".bridge.restart").is_file()


def test_bridge_lifecycle_calls_come_only_from_the_web_ui(tmp_path, monkeypatch):
    from src.ui.routes import bridge_routes
    monkeypatch.setattr(bridge_routes, "ROOT", tmp_path)
    headers = {"x-bridge-ui": "1"}  # a session's curl has the header but no browser Origin
    for path in ("/web/api/restart", "/web/api/stop", "/web/api/update"):
        assert ui_request(tmp_path, "POST", path, headers=headers).status_code == 403
    assert not (tmp_path / ".bridge.restart").exists()


def test_bridge_lifecycle_waits_for_working_sessions():
    from types import SimpleNamespace

    from src.ui.api import UIApi
    busy = SimpleNamespace(list=lambda: [SimpleNamespace(state="streaming")])
    with pytest.raises(BridgeError) as error:
        UIApi(busy, None).bridge._ensure_idle()
    assert error.value.status == 409
    idle = SimpleNamespace(list=lambda: [SimpleNamespace(state="idle")])
    UIApi(idle, None).bridge._ensure_idle()


def test_restart_bridge_runs_the_relaunch_script_without_an_update(tmp_path, monkeypatch):
    from src.ui.routes import bridge_routes
    started = []

    async def spawn(*argv, **options):
        started.append(argv)
    monkeypatch.setattr(bridge_routes, "ROOT", tmp_path)
    monkeypatch.setattr(bridge_routes.os, "_exit", lambda code: None)
    monkeypatch.setattr(bridge_routes.asyncio, "create_subprocess_exec", spawn)
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}
    assert ui_request(tmp_path, "POST", "/web/api/restart", headers=same).status_code == 204
    assert started[0][-3:] == ("-Port", "29654", "-NoUpdate")


def test_update_status_and_log(tmp_path, monkeypatch):
    from src.ui.routes import bridge_routes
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
    monkeypatch.setattr(bridge_routes.asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(bridge_routes, "ROOT", tmp_path)
    get = lambda path: ui_request(tmp_path, "GET", path, headers=same)
    assert get("/web/api/update").json() == {"available": True, "message": "New release v9.9.9 (installed: 0.2.9)."}
    assert get("/web/api/update").json()["available"] is False
    assert get("/web/api/update").status_code == 502
    (tmp_path / ".update.log").write_text("Updated to v9.9.9.", encoding="utf-8")
    assert get("/web/api/update/log").json() == {"log": "Updated to v9.9.9."}
    assert get("/web/api/update/log").json() == {"log": ""}


def test_log_file_is_added_and_an_unusable_folder_is_not_fatal(tmp_path):
    config = log_config(tmp_path / "log")
    assert config["handlers"]["file"]["filename"] == str(tmp_path / "log" / "bridge.log")
    assert "file" not in config["loggers"]["uvicorn.access"]["handlers"]
    (tmp_path / "taken").write_text("")
    assert "file" not in log_config(tmp_path / "taken")["handlers"]
