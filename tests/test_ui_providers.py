"""Providers: their models, environment and availability."""
import asyncio
import json
import os

from src.providers import api_providers
from src.tiers import load_tiers
from src.ui.providers.provider_models import guess_provider, infer_provider, tier_models
from src.ui.sessions.session_manager import SessionManager
from src.ui.store import Store
from tests.ui_fakes import (
    FakeProcess,
    ui_request,
)


def test_codex_window_takes_the_smallest_tier_window(tmp_path, monkeypatch):
    from src.ui.providers.provider_environment import codex_window
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    models = [{"slug": "gpt-a", "context_window": 400000, "effective_context_window_percent": 50},
              {"slug": "gpt-b", "context_window": 272000}]
    (tmp_path / "models_cache.json").write_text(json.dumps({"models": models}))
    assert codex_window({"sonnet": "gpt-a", "opus": "gpt-b"}) == 200000
    assert codex_window({"sonnet": "gpt-a", "opus": "gpt-unknown"}) is None


def test_router_env_comes_from_the_script_and_errors_show_its_message(tmp_path, monkeypatch):
    from src.ui.providers import provider_environment
    script = tmp_path / "switch.ps1"
    monkeypatch.setattr(provider_environment, "_SWITCH_PROVIDER", script)
    script.write_text('\'{"variables":{"ANTHROPIC_BASE_URL":"http://router","ANTHROPIC_AUTH_TOKEN":"k1",'
                      '"CLAUDE_CODE_MAX_CONTEXT_TOKENS":null}}\'', encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "must-not-leak")

    async def run():
        launched = []

        async def launcher(argv, env, cwd):
            launched.append((argv, env))
            return FakeProcess()

        manager = SessionManager(Store(tmp_path / "ui"), launcher)
        await manager.create(str(tmp_path), "minimax", "sonnet", "low", "plan")
        argv, env = launched[0]
        assert env["ANTHROPIC_BASE_URL"] == "http://router" and env["ANTHROPIC_AUTH_TOKEN"] == "k1"
        assert argv[argv.index("--permission-mode") + 1] == "plan"
        script.write_text('\'{"error":"MiniMax API: not set up. Run setup.bat routers."}\'', encoding="utf-8")
        try:
            await manager.create(str(tmp_path), "deepseek", "sonnet", "low", "default")
            raise AssertionError("an error answer must stop the session")
        except ValueError as error:
            assert str(error) == "MiniMax API: not set up. Run setup.bat routers."
        assert len(manager.list()) == 1
        await manager.shutdown()

    asyncio.run(run())


def test_providers_label_tiers_with_the_model_behind_them(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    (tmp_path / "routers.json").write_text(json.dumps({"deepseek": {"key": "secret", "opus": "combo/heavy"}, "omniroute": {"key": "secret"}}))
    providers = ui_request(tmp_path, "GET", "/web/api/providers").json()
    assert [row["id"] for row in providers] == ["freemodels", "codex", "claude", *api_providers()]
    rows = {row["id"]: row for row in providers}
    assert rows["deepseek"]["model_labels"]["opus"] == "Heavy · combo/heavy"
    assert rows["codex"]["model_labels"]["fable"].startswith("Extreme")
    assert list(rows["claude"]["models"]) == ["haiku", "sonnet", "opus", "fable"]
    assert rows["claude"]["model_labels"]["fable"].startswith("Extreme · claude-")
    assert rows["claude"]["usable"] is True
    assert rows["codex"]["usable"] is False  # no login in tmp_path
    assert "secret" not in json.dumps(rows)


def test_test_route_checks_provider_and_model(tmp_path, monkeypatch):
    from src.ui.providers.model_probe import ModelProbe
    from src.ui.routes import provider_routes

    async def usable(provider):
        return provider == "claude"

    async def probe(self, provider, model):
        return model == "opus", "Answered." if model == "opus" else "No key."
    monkeypatch.setattr(provider_routes, "usable", usable)
    monkeypatch.setattr(ModelProbe, "probe", probe)
    same = {"origin": "http://127.0.0.1:29654", "x-bridge-ui": "1"}

    def call(**body):
        return ui_request(tmp_path, "POST", "/web/api/test", json=body, headers=same).json()
    assert call(provider="claude") == {"ok": True, "message": "Claude is available."}
    assert call(provider="deepseek")["ok"] is False
    assert call(provider="deepseek", model="opus")["ok"] is True
    assert call(provider="deepseek", model="haiku") == {"ok": False, "message": "No key."}


def test_sessions_do_not_inherit_the_bridge_venv(tmp_path, monkeypatch):
    from src.ui.providers import provider_environment

    own = str(tmp_path / ".venv" / ("Scripts" if os.name == "nt" else "bin"))
    monkeypatch.setattr(provider_environment.sys, "prefix", str(tmp_path / ".venv"))
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / ".venv"))
    monkeypatch.setenv("PATH", os.pathsep.join([own, str(tmp_path)]))
    env = asyncio.run(provider_environment.provider_environment("claude"))
    assert env["PATH"] == str(tmp_path) and "VIRTUAL_ENV" not in env


def test_api_providers_table_is_complete():
    table = api_providers()
    assert table["deepseek"]["sonnet"] == "deepseek-flash"
    assert (table["openai"]["auth"], table["anthropic"]["auth"]) == ("bridge", "api_key")
    for provider_id, entry in table.items():
        assert entry["url"].startswith("https://")
        if provider_id != "anthropic":  # Claude's own models: no tiers and no window to choose
            assert entry["window"] > 0 and all(entry[tier] for tier in ("haiku", "sonnet", "opus", "fable"))


def test_openrouter_claude_ids_stay_with_openrouter(tmp_path, monkeypatch):
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    assert api_providers()["openrouter"]["models_url"].endswith("/models/user")  # the public list accepts any key
    assert guess_provider(tier_models("openrouter")["opus"]) == ("openrouter", "opus")
    assert guess_provider("claude-opus-5-6") == ("claude", "opus")


def test_openai_and_anthropic_do_not_take_over_other_conversations(tmp_path, monkeypatch):

    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    codex = load_tiers()["sonnet"]
    assert guess_provider(tier_models("openai")["sonnet"])[0] == "codex"
    assert guess_provider(codex)[0] == "codex"
    assert guess_provider("claude-sonnet-5-5") == ("claude", "sonnet")
    assert infer_provider({"origin": "anthropic", "model": "claude-haiku-5-5"}) == ("anthropic", "haiku")


def test_freemodels_picker_lists_tiers_and_pinned_models_only():
    from types import SimpleNamespace

    from src.ui.routes.provider_routes import ProviderRoutes

    async def models():
        return rows

    rows = [{"id": "freemodels-light", "group": 0}, {"id": "freemodels-pinned", "group": 1},
              {"id": "freemodels-other", "label": "Other", "group": 2}]
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(freemodels=SimpleNamespace(models=models))))
    response = asyncio.run(ProviderRoutes().providers(request))
    row = next(row for row in json.loads(response.body) if row["id"] == "freemodels")
    assert row["models"] == ["freemodels-light", "freemodels-pinned"]
    assert row["model_labels"]["freemodels-other"] == "Other"


def test_auto_routing_picks_a_tier_and_falls_back_to_standard(tmp_path):
    from src.ui.sessions.tier_router import TierRouter

    class Process:
        returncode = 0

        def __init__(self, answer):
            self.answer = answer

        async def communicate(self, data):
            return self.answer, b""

    async def run(answer):
        async def environment(*args):
            return {}

        async def launcher(argv, env, cwd):
            return Process(answer)
        return await TierRouter(environment, launcher).pick("claude", "sonnet", "rename this variable")

    assert asyncio.run(run(b"Opus.")) == "opus"
    assert asyncio.run(run(b"unclear")) == "sonnet"
