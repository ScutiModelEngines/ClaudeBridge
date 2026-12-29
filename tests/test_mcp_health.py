import asyncio
from unittest.mock import AsyncMock, MagicMock

from src.mcp_servers import health


def test_rejects_untrusted_and_disabled(monkeypatch):
    monkeypatch.setattr(health.catalog, "states", lambda: [
        {"id": "custom", "group": "own", "enabled": True},
        {"id": "off", "enabled": False},
    ])
    monkeypatch.setattr(health.own_servers, "load", lambda: {"custom": {"kind": "command"}})
    probe = AsyncMock()
    monkeypatch.setattr(health, "_probe", probe)
    for name, reason in [("custom", "unsupported-transport"), ("off", "disabled"), ("unknown", "unavailable")]:
        assert asyncio.run(health.check(name))["reason"] == reason
    probe.assert_not_called()


def test_http_handshake_without_rotation(monkeypatch):
    monkeypatch.setattr(health.catalog, "states", lambda: [{"id": "remote", "group": "own", "enabled": True}])
    monkeypatch.setattr(health.own_servers, "load", lambda: {"remote": {"kind": "http", "url": "https://example.invalid"}})
    monkeypatch.setattr(health.own_servers, "opened_secrets", lambda entry: {})
    rotate = MagicMock()
    monkeypatch.setattr(health.own_servers, "choose_account", rotate)
    transport = MagicMock()
    transport.return_value.__aenter__.return_value = (object(), object())
    monkeypatch.setattr(health, "streamable_http_client", transport)
    client = MagicMock()
    session = client.return_value.__aenter__.return_value
    monkeypatch.setattr(health, "ClientSession", client)
    assert asyncio.run(health.check("remote"))["state"] == "healthy"
    session.initialize.assert_awaited_once()
    session.list_tools.assert_awaited_once()
    session.call_tool.assert_not_called()
    rotate.assert_not_called()
    transport.return_value.__aexit__.assert_awaited_once()


def test_failure_privacy_and_timeout(monkeypatch):
    monkeypatch.setattr(health, "_resolve", lambda name: ("http", name, {}, None))
    monkeypatch.setattr(health, "_probe", AsyncMock(side_effect=RuntimeError("private")))
    assert "private" not in str(asyncio.run(health.check("test")))
    monkeypatch.setattr(health, "TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(health, "_probe", lambda *args: asyncio.sleep(1))
    assert asyncio.run(health.check("test"))["reason"] == "timed-out"
