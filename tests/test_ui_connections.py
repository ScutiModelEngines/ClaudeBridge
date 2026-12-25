"""The Connections dialog."""
import asyncio
import json

import httpx
import pytest

from src.app import build_app
from src.errors import BridgeError
from src.ui.providers.connection_form import clean_url
from src.ui.providers.connection_rows import key_row


def test_api_key_address_rules_and_saved_window():
    assert clean_url("http://scutiserver1.local:29651/v1", plain_http=True) == "http://scutiserver1.local:29651"
    assert clean_url("https://api.example.com/anthropic/v1/") == "https://api.example.com/anthropic"
    assert clean_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    for bad in ("http://api.example.com", "https://me:pw@api.example.com", "https://api.example.com?a=1", "ftp://x"):
        with pytest.raises(BridgeError):
            clean_url(bad)
    row = key_row("minimax", {"name": "MiniMax API", "window": 1000000, "opus": "a"},
                   {"url": "https://x", "window": 5000, "key": "0f"})
    assert (row["window"], row["has_key"], row["opus"]) == (5000, True, "a")


def test_connections_save_keeps_key_only_for_the_same_address(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)

    async def scenario():
        app = build_app(tmp_path)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            url = "http://localhost:1"
            first, second = await asyncio.gather(
                client.put("/web/api/connections/openai", json={"url": url, "key": "secret-fixture"}),
                client.put("/web/api/connections/freemodels", json={"url": "http://lan.local:2", "key": "other-fixture"}),
            )
            assert first.status_code == 200 and first.json()["ready"] and "secret-fixture" not in first.text
            assert second.status_code == 200 and second.json()["ready"] and "other-fixture" not in second.text
            assert first.json()["sonnet"] == "gpt-6.1-sol"
            lan = {"url": "http://lan.local:2"}
            for sent, shown in (({"window": 64000}, 64000), ({}, 64000), ({"window": None}, 128000)):  # null: the default
                assert (await client.put("/web/api/connections/freemodels", json={**lan, **sent})).json()["window"] == shown
            kept = await client.put("/web/api/connections/openai", json={"url": url, "sonnet": "gpt-x"})
            assert (kept.json()["has_key"], kept.json()["sonnet"]) == (True, "gpt-x")
            moved = await client.put("/web/api/connections/openai", json={"url": "http://localhost:3"})
            assert moved.status_code == 400
            listed = await client.get("/web/api/connections")
            rows = {row["id"]: row for row in listed.json()["providers"]}
            assert rows["freemodels"]["ready"] and rows["freemodels"]["url"] == "http://lan.local:2"
            assert rows["openai"]["ready"] and rows["openai"]["sonnet"] == "gpt-x"
            assert "secret-fixture" not in listed.text and "other-fixture" not in listed.text

    asyncio.run(scenario())


def test_an_abandoned_login_kills_the_whole_process_tree(monkeypatch):
    from src.ui.providers import codex_login

    class Stuck:
        pid = 4321
        returncode = None
        killed = False

        async def wait(self):
            await asyncio.sleep(60)

        def kill(self):
            self.killed = True

    class Killer:
        async def wait(self):
            return 0

    spawned = []

    async def fake_exec(*argv, **options):
        spawned.append(argv)
        return Killer()

    monkeypatch.setattr(codex_login, "_LOGIN_SECONDS", 0.01)
    monkeypatch.setattr(codex_login.os, "name", "nt")
    monkeypatch.setattr(codex_login.asyncio, "create_subprocess_exec", fake_exec)
    process = Stuck()
    asyncio.run(codex_login.CodexLogin._end(process))
    assert spawned == [("taskkill", "/PID", "4321", "/T", "/F")] and process.killed


def test_connections_openai_and_anthropic(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)
    asked = []
    real = httpx.AsyncClient

    def listing(request):
        asked.append(request)
        return httpx.Response(200, json={"data": [{"id": "gpt-9"}, {"id": "whisper-1"}]})

    async def scenario():
        app = build_app(tmp_path)
        monkeypatch.setattr("src.ui.providers.model_catalog.httpx.AsyncClient",
                            lambda **options: real(transport=httpx.MockTransport(listing)))
        async with real(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
                        headers={"X-Bridge-UI": "1"}) as client:
            refused = await client.put("/web/api/connections/openai",
                                       json={"url": "https://proxy.example", "key": "k1", "sonnet": "o9"})
            assert refused.status_code == 400
            await client.put("/web/api/connections/openai", json={"url": "https://proxy.example", "key": "k1"})
            saved = await client.put("/web/api/connections/anthropic",
                                     json={"url": "https://api.anthropic.com", "key": "k2"})
            assert (saved.json()["ready"], saved.json()["tiers"], saved.json()["window"]) == (True, True, None)
            bad = await client.put("/web/api/connections/anthropic",
                                   json={"url": "https://api.anthropic.com", "sonnet": "gpt-x"})
            assert bad.status_code == 400
            listed = await client.get("/web/api/connections/openai/models")
            assert listed.json() == {"models": ["gpt-9"]}
            await client.get("/web/api/connections/anthropic/models")

    asyncio.run(scenario())
    # The key goes to the saved address, never to the table's models_url.
    assert [str(request.url) for request in asked] == ["https://proxy.example/v1/models",
                                                       "https://api.anthropic.com/v1/models?limit=1000"]
    assert asked[0].headers["authorization"] == "Bearer k1"
    assert asked[1].headers["x-api-key"] == "k2" and "authorization" not in asked[1].headers


def test_connections_claude_saves_tier_models(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)
    monkeypatch.setattr("src.ui.routes.connection_routes.ROOT", tmp_path)
    monkeypatch.setattr("src.tiers.ROOT", tmp_path)
    monkeypatch.setattr("src.tiers.load_claude_tiers.__defaults__", (tmp_path, False))
    (tmp_path / "claude-models.default.json").write_text('{"sonnet": "claude-s", "opus": "claude-o"}', encoding="utf-8")

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            bad = await client.put("/web/api/connections/claude", json={"sonnet": "gpt-x"})
            good = await client.put("/web/api/connections/claude", json={"sonnet": "claude-new"})
            return bad.status_code, good.json()

    status, row = asyncio.run(scenario())
    assert status == 400
    assert (row["sonnet"], row["opus"], row["tiers"]) == ("claude-new", "claude-o", True)
    assert json.loads((tmp_path / "claude-models.json").read_text())["sonnet"] == "claude-new"


def test_model_updates_pick_newer_version_of_the_same_model():
    from src.model_updates import newer_model, updates
    assert newer_model("gpt-6.1-sol", ["gpt-6.2-sol", "gpt-6.3-terra", "gpt-6.0-sol"]) == "gpt-6.2-sol"
    assert newer_model("gpt-6.2-sol", ["gpt-6.2-sol", "gpt-6.2-terra"]) is None
    assert newer_model("claude-opus-4-5", ["claude-opus-5-5", "claude-sonnet-9-9"]) == "claude-opus-5-5"
    # A dated snapshot of the same version is not newer than the alias; a later snapshot is newer than an earlier one.
    assert newer_model("claude-sonnet-4-5", ["claude-sonnet-4-5-20250929"]) is None
    assert newer_model("claude-sonnet-4-5-20250101", ["claude-sonnet-4-5-20250929"]) == "claude-sonnet-4-5-20250929"
    from src.model_updates import newest_with, split_older
    assert split_older(["gpt-6-sol", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-5.6-terra"]) == (
        ["gpt-6.1-sol", "gpt-6.1-terra"], ["gpt-6-sol", "gpt-5.6-terra"])
    assert newest_with(["claude-opus-4-1", "claude-opus-5-5", "claude-sonnet-9-9"], "opus") == "claude-opus-5-5"
    assert updates({"haiku": "gpt-1-a", "opus": "gpt-2-b"}, ["gpt-2-a"]) == {"haiku": "gpt-2-a"}


def test_connections_updates_route_recommends_without_changing_tiers(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)
    monkeypatch.setattr("src.ui.routes.connection_routes.ROOT", tmp_path)
    monkeypatch.setattr("src.tiers.load_tiers.__defaults__", (tmp_path, False))
    monkeypatch.setattr("src.tiers.load_claude_tiers.__defaults__", (tmp_path, False))
    (tmp_path / "models.default.json").write_text('{"sonnet": "gpt-6.1-sol"}', encoding="utf-8")
    (tmp_path / "claude-models.default.json").write_text('{"sonnet": "claude-sonnet-5-5"}', encoding="utf-8")
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": [
        {"slug": "gpt-6.1-sol", "visibility": "list"}, {"slug": "gpt-6.2-sol", "visibility": "list"}]}), encoding="utf-8")

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            codex = (await client.get("/web/api/connections/codex/updates")).json()
            claude = (await client.get("/web/api/connections/claude/updates")).json()
            return codex, claude

    codex, claude = asyncio.run(scenario())
    assert codex["updates"] == {"sonnet": "gpt-6.2-sol"}
    assert claude["checked"] is False and claude["updates"] == {}  # no Anthropic key saved
    assert claude["models"] == ["claude-sonnet-5-5"] and claude["recommended"] == {"sonnet": "claude-sonnet-5-5"}
    assert not (tmp_path / "models.json").exists()


def test_connections_updates_route_for_openai_lists_current_and_old(tmp_path, monkeypatch):
    from src.ui.providers import model_catalog
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)

    asked = []

    async def listing(provider_id, spec):
        asked.append(provider_id)
        return ["gpt-5.6-sol", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra"]

    monkeypatch.setattr(model_catalog, "listed_models", listing)

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            first = (await client.get("/web/api/connections/openai/updates")).json()
            await client.get("/web/api/connections/openai/updates")  # cached
            await client.get("/web/api/connections/openai/updates?refresh=1")  # asks again
            return first

    answer = asyncio.run(scenario())
    assert asked == ["openai", "openai"]
    assert answer["checked"] is True
    assert answer["models"][0] == "gpt-6.2-sol" and "gpt-5.6-sol" in answer["old"]
    assert answer["recommended"]["opus"] == "gpt-6.2-sol"
    assert answer["updates"]  # the shipped haiku/sonnet picks have newer versions in this list


def test_connections_updates_route_for_minimax_lists_shipped_models_unchecked(tmp_path, monkeypatch):
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            return (await client.get("/web/api/connections/minimax/updates")).json()

    answer = asyncio.run(scenario())
    assert answer["checked"] is False  # MiniMax publishes no model list
    assert "MiniMax-M4" in answer["models"]


def test_default_model_is_saved_checked_and_started_on(tmp_path, monkeypatch):
    from src.default_models import load_default, model_argument
    from src.ui.providers.provider_models import guess_provider
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    monkeypatch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)
    monkeypatch.setattr("src.ui.routes.connection_routes.ROOT", tmp_path)

    async def scenario():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1",
                                     headers={"X-Bridge-UI": "1"}) as client:
            async def put(provider, **body):
                return await client.put(f"/web/api/connections/{provider}", json=body)

            router = {"url": "https://openrouter.ai/api"}
            saved = await put("openrouter", **router, key="k", model=" openai/gpt-6.2:free ")
            assert saved.json()["model"] == "openai/gpt-6.2:free"
            assert (await put("openrouter", **router)).json()["model"] == "openai/gpt-6.2:free"  # left out: kept
            assert (await put("freemodels", url="http://lan.local:2", model="freemodels-heavy")).status_code == 200
            row = (await put("freemodels", url="http://lan.local:2", opus="freemodels-qwen4")).json()
            assert row["tiers"] and (row["haiku"], row["opus"]) == ("freemodels-light", "freemodels-qwen4")
            assert (await put("freemodels", url="http://lan.local:2", opus="gpt-6.2-sol")).status_code == 400
            assert (await put("codex", sonnet="gpt-6.1-sol", model="gpt-6-old")).json()["model"] == "gpt-6-old"
            for provider, body in (("openrouter", {**router, "model": "--flag"}), ("codex", {"sonnet": "gpt-x", "model": "o9"}),
                                   ("claude", {"sonnet": "claude-s", "model": "gpt-x"}),
                                   ("freemodels", {"url": "http://lan.local:2", "model": "sonnet"})):
                assert (await put(provider, **body)).status_code == 400
            await client.put("/web/api/settings", json={"default_provider": "codex", "default_model": "opus"})
            assert (await client.get("/web/api/settings")).json()["default_model"] == "default"
            assert guess_provider("openai/gpt-6.2:free") == ("openrouter", "default")
            assert model_argument("openrouter", "default") == "openai/gpt-6.2:free"
            await put("codex", sonnet="gpt-6.1-sol", model="")
            assert (await client.get("/web/api/settings")).json()["default_model"] == "opus"
            await client.delete("/web/api/connections/openrouter")
            assert load_default("openrouter") is None and model_argument("openrouter", "default") == "sonnet"

    asyncio.run(scenario())
