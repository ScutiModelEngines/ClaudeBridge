import pytest


@pytest.fixture(autouse=True)
def bridge_home(tmp_path_factory, monkeypatch):
    """No test reads or writes the real ~/.claude-bridge: the session runner writes MCP files there."""
    folder = tmp_path_factory.mktemp("bridge-home")
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(folder))
    monkeypatch.setattr("src.ui.sandbox.ssh_config.CONFIG", folder / "ssh-config")  # nor the real SSH config
    return folder
