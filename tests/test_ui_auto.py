"""Auto: which model picks the tier, what happens without an answer, and how the settings and the terminal reach it."""
import asyncio

import httpx

from src.app import build_app
from src.ui.sessions.session import Session
from src.ui.sessions.session_manager import SessionManager
from src.ui.sessions.tier_router import TierRouter
from src.ui.store import Store
from tests.ui_fakes import FakeProcess, ui_request


class Answer:
    def __init__(self, text, returncode=0):
        self.text, self.returncode = text, returncode

    async def communicate(self, data):
        return self.text.encode(), None


def test_the_saved_model_picks_and_a_failure_is_no_pick():
    async def run():
        asked, saved = [], {"auto_provider": "", "auto_model": ""}
        answer = Answer("Opus.")

        async def environment(provider, model):
            asked.append((provider, model))
            return {}

        async def launcher(argv, env, cwd):
            assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"  # else a weak model follows the user's rules instead
            asked.append(argv[argv.index("--model") + 1])
            return answer

        async def settings():
            return saved

        router = TierRouter(environment, launcher, settings)
        assert await router.pick("codex", "x") == "opus" and asked == [("codex", "haiku"), "haiku"]
        asked.clear()
        assert await router.pick("freemodels", "x") == "opus" and asked[1] == "freemodels-light"
        asked.clear()
        saved.update(auto_provider="claude", auto_model="sonnet")
        assert await router.pick("freemodels", "x") == "opus" and asked == [("claude", "sonnet"), "sonnet"]
        for answer in (Answer("no idea"), Answer("API error: opus is overloaded", 1)):
            assert await router.pick("codex", "x") is None

    asyncio.run(run())


def test_freerouter_gets_its_own_tier_ids_and_standard_with_a_notice(tmp_path, monkeypatch):
    async def run():
        picks = {"hard": "opus", "lost": None}

        async def pick(self, provider, text):
            return picks[text]

        async def launcher(argv, env, cwd):
            return process

        async def environment(provider, model=None):
            return {}

        monkeypatch.setattr("src.ui.sessions.session_manager.provider_environment", environment)
        monkeypatch.setattr(TierRouter, "pick", pick)
        for text, model, notices in (("hard", "freemodels-heavy", 0), ("lost", "freemodels-standard", 1)):
            process = FakeProcess()
            manager = SessionManager(Store(tmp_path / text), launcher)
            session = await manager.create(str(tmp_path), "freemodels", "freemodels-light", "medium", "default")
            await manager.update(session.id, auto=True)
            await manager.turns.send(session.id, text)
            assert process.stdin.lines[0]["request"] == {"subtype": "set_model", "model": model}
            assert session.model == model
            assert sum("Auto got no answer" in event.get("text", "") for event in manager._sessions[session.id].ring
                       if event["type"] == "notice") == notices
            await manager.shutdown()

    asyncio.run(run())


def test_settings_check_the_pair_and_the_terminal_asks_it(tmp_path, monkeypatch):
    async def pick(self, provider, text):
        return "opus"

    monkeypatch.setattr(TierRouter, "pick", pick)

    async def run():
        transport = httpx.ASGITransport(app=build_app(tmp_path))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", headers={"X-Bridge-UI": "1"}) as client:
            async def save(provider, model):
                return (await client.put("/web/api/settings", json={"auto_provider": provider, "auto_model": model})).status_code

            async def ask(**headers):
                return await client.post("/auto/tier", json={"provider": "codex", "text": "x"}, headers=headers)

            assert (await ask()).json() == {"own": True}
            for pair in (("codex", ""), ("", "haiku"), ("codex", "freemodels-light"), ("freemodels", "haiku"), ("nobody", "haiku")):
                assert await save(*pair) == 400
            assert await save("freemodels", "freemodels-light") == 200
            assert (await ask()).json() == {"tier": "opus"}
            assert (await ask(origin="http://evil.example")).status_code == 403
            assert await save("", "") == 200 and (await ask()).json() == {"own": True}

    asyncio.run(run())


def test_a_session_can_start_on_auto(tmp_path, monkeypatch):
    async def create(self, cwd, provider, model, effort, permission_mode, auto=False, **rest):
        return Session("s", "S", cwd, provider, model, effort, permission_mode, "idle", 0, 0, 0, None, auto=auto)

    monkeypatch.setattr(SessionManager, "create", create)

    def start(**extra):
        return ui_request(tmp_path, "POST", "/web/api/sessions", headers={"X-Bridge-UI": "1"},
                          json={"cwd": str(tmp_path), "provider": "claude", "model": "sonnet", **extra})

    started = start(auto=True)
    assert started.status_code == 201 and started.json()["auto"] is True
    assert start().json()["auto"] is False
    assert start(auto="yes").status_code == 400
