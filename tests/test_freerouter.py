"""The relay to FreeRouter. A mock service stands in for it; no network."""
import asyncio
import json

import httpx
import pytest

from src import freerouter_client
from src.app import build_app
from src.mcp_servers.router_settings import Router

KEY = "fr_mock"
BODY = {"model": "light", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
SSE = {"content-type": "text/event-stream"}
STOP = b'event: message_stop\ndata: {"type":"message_stop"}\n\n'
MODELS = {"data": [{"id": "light", "display_name": "Light", "available": True, "tier": "light", "group": 0,
                    "pinned": False},
                   {"id": "freerouter-qwen4", "display_name": "Qwen4", "available": False, "tier": None, "group": 1,
                    "pinned": True}]}


class Chunks(httpx.AsyncByteStream):
    def __init__(self, *parts, fail=False, wait=0):
        self.parts, self.fail, self.wait, self.closed = parts, fail, wait, False

    async def __aiter__(self):
        for part in self.parts:
            yield part
        await asyncio.sleep(self.wait)
        if self.fail:
            raise httpx.ReadError("secret detail")

    async def aclose(self):
        self.closed = True


class Service:
    """FreeRouter as the bridge sees it."""

    def __init__(self):
        self.asked = []
        self.answer = lambda: httpx.Response(200, headers=SSE, content=b"event: ping\ndata: {}\n\n" + STOP)
        self.view = {"route": None, "answered": []}
        self.models = lambda: httpx.Response(200, json=MODELS)

    async def __call__(self, request):
        self.asked.append(request)
        assert request.headers["authorization"] == f"Bearer {KEY}"
        if request.url.path == "/v1/route":
            return httpx.Response(200, json=self.view)
        if request.url.path == "/v1/models":
            return self.models()
        result = self.answer()
        return await result if asyncio.iscoroutine(result) else result


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(freerouter_client, "load", lambda: Router("http://router.test:29659", KEY))
    return Service()


def run(service, tmp_path, check):
    async def main():
        app = build_app(tmp_path, transport=httpx.MockTransport(service))
        relay = app.state.freemodels
        relay._poll_interval = 0.01
        relay.news.listeners = []
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:29654") as client:
            await check(client, relay)
    asyncio.run(main())


def ask(client, session="s-1", **changes):
    return client.post("/freemodels/v1/messages", json={**BODY, **changes},
                       headers={"x-claude-code-session-id": session, "x-api-key": "local"})


def test_an_answer_passes_through_with_the_saved_key(service, tmp_path):
    async def check(client, relay):
        answer = await ask(client)
        assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/event-stream")
        assert answer.content == b"event: ping\ndata: {}\n\n" + STOP
        sent = service.asked[-1]
        assert str(sent.url) == "http://router.test:29659/v1/messages" and json.loads(sent.content) == BODY
        assert sent.headers["x-claude-code-session-id"] == "s-1" and "x-api-key" not in sent.headers
        service.answer = lambda: httpx.Response(200, json={"input_tokens": 7})
        count = await client.post("/freemodels/v1/messages/count_tokens", json=BODY)
        assert count.json() == {"input_tokens": 7}
    run(service, tmp_path, check)


def test_an_error_keeps_its_status_message_and_retry_headers(service, tmp_path):
    error = {"type": "error", "error": {"type": "rate_limit_error", "message": "limit reached"}}
    service.answer = lambda: httpx.Response(429, json=error, headers={"retry-after": "12", "x-should-retry": "false"})

    async def check(client, relay):
        answer = await ask(client)
        assert (answer.status_code, answer.json()) == (429, error)
        assert (answer.headers["retry-after"], answer.headers["x-should-retry"]) == ("12", "false")
    run(service, tmp_path, check)


def test_a_refused_key_never_looks_like_a_claude_login_problem(service, tmp_path):
    service.answer = lambda: httpx.Response(401, json={"error": {"message": "x"}})

    async def check(client, relay):
        answer = await ask(client)
        assert answer.status_code == 502 and "client key" in answer.json()["error"]["message"]
        assert answer.headers["x-should-retry"] == "false" and KEY not in answer.text
    run(service, tmp_path, check)


def test_without_a_reachable_service_every_route_says_so(service, tmp_path, monkeypatch):
    async def down(request):
        raise httpx.ConnectError("secret detail")

    async def check(client, relay):
        for answer in (await ask(client), await client.get("/web/api/freemodels/choices")):
            assert answer.status_code == 502 and "does not answer at router.test:29659" in answer.text
            assert "secret" not in answer.text
        assert (await client.get("/freemodels/route?session=s-1")).json() == {"route": None, "answered": []}
        row = next(row for row in (await client.get("/web/api/providers")).json() if row["id"] == "freemodels")
        assert row["label"] == "FreeRouter" and row["usable"] is False
        monkeypatch.setattr(freerouter_client, "load", lambda: None)
        answer = await ask(client)
        assert answer.status_code == 503 and "not set up" in answer.text
    run(down, tmp_path, check)


def test_a_web_page_in_place_of_the_service_is_an_error(service, tmp_path):
    service.answer = lambda: httpx.Response(200, text="<html>", headers={"content-type": "text/html"})
    service.models = lambda: httpx.Response(200, text="<html>")

    async def check(client, relay):
        assert (await ask(client)).status_code == 502
        assert (await client.get("/web/api/freemodels/choices")).status_code == 502
    run(service, tmp_path, check)


def test_a_broken_stream_ends_in_an_error_event(service, tmp_path):
    service.answer = lambda: httpx.Response(200, headers=SSE, stream=Chunks(b"event: ping\ndata: {}\n\n", fail=True))

    async def check(client, relay):
        answer = await ask(client)
        assert answer.text.count("event: error") == 1 and "secret" not in answer.text
    run(service, tmp_path, check)


def test_only_new_routes_are_announced_and_before_the_message_ends(service, tmp_path):
    def row(at, answered):
        return {"source": "OmniRoute", "model": "m", "at": at, "answered": answered, "tokens_per_s": None}

    seen = []
    service.view = {"route": row(5, False), "answered": [row(6, True)]}  # from before the bridge started

    async def slow():
        service.view = {"route": row(7, False), "answered": [row(6, True)]}
        await asyncio.sleep(0.08)

        async def parts():
            yield b"event: x\ndata: {}\n\n"
            yield STOP
            service.view = {"route": row(7, False), "answered": [row(6, True), row(8, True)]}
        return httpx.Response(200, headers=SSE, content=parts())
    service.answer = slow

    async def check(client, relay):
        relay.news.listeners.append(lambda session, info: seen.append((session, info["at"])))
        async with client.stream("POST", "/freemodels/v1/messages", json=BODY,
                                 headers={"x-claude-code-session-id": "s-1"}) as answer:
            async for text in answer.aiter_text():
                if "message_stop" in text:
                    seen.append("end")
        assert seen == [("s-1", 7), ("s-1", 8), "end"]
        await ask(client, session="bad id!")  # no session: nothing to look up
        assert len(seen) == 3
    run(service, tmp_path, check)


@pytest.mark.parametrize("started", [False, True])
def test_a_client_that_leaves_closes_the_upstream_call(service, tmp_path, started):
    body = Chunks(b"event: ping\ndata: {}\n\n", wait=30)
    cancelled = []

    async def answer():
        try:
            if not started:
                await asyncio.sleep(30)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise
        return httpx.Response(200, headers=SSE, stream=body)
    service.answer = answer

    async def main():
        app = build_app(tmp_path, transport=httpx.MockTransport(service))
        left = asyncio.Event()
        messages = [{"type": "http.request", "body": json.dumps(BODY).encode(), "more_body": False}]

        async def receive():
            if messages:
                return messages.pop()
            await left.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            pass
        scope = {"type": "http", "method": "POST", "path": "/freemodels/v1/messages", "query_string": b"",
                 "headers": [(b"host", b"127.0.0.1:29654")], "asgi": {"spec_version": "2.0"}, "http_version": "1.1"}
        call = asyncio.create_task(app(scope, receive, send))
        await asyncio.sleep(0.1)
        left.set()
        await asyncio.wait_for(call, 3)
    asyncio.run(main())
    assert body.closed if started else cancelled


def test_choices_list_tiers_and_named_models(service, tmp_path):
    async def check(client, relay):
        answer = (await client.get("/web/api/freemodels/choices")).json()
        assert [row["id"] for row in answer["tiers"]] == ["light"]
        assert [(row["label"], row["available"]) for row in answer["models"]] == [("Light", True), ("Qwen4", False)]
    run(service, tmp_path, check)


def test_a_tier_runs_on_the_model_set_for_it(service, tmp_path, bridge_home):
    def tiers(**entry):
        (bridge_home / "routers.json").write_text(json.dumps({"freemodels": entry}))

    async def check(client, relay):
        tiers(haiku="freemodels-light")
        light = (await client.get("/web/api/freemodels/choices")).json()["tiers"][0]
        assert (light["label"], light["available"]) == ("Light", True)
        tiers(haiku="freemodels-qwen4", sonnet="standard", opus="not a model")
        await ask(client, model="freemodels-light")
        assert json.loads(service.asked[-1].content)["model"] == "freerouter-qwen4"
        await ask(client)
        assert json.loads(service.asked[-1].content) == {**BODY, "model": "freerouter-qwen4"}
        for model in ("standard", "heavy", "freerouter-other"):
            await ask(client, model=model)
            assert json.loads(service.asked[-1].content)["model"] == model
        await client.post("/freemodels/v1/messages/count_tokens", json=BODY)
        assert json.loads(service.asked[-1].content)["model"] == "freerouter-qwen4"
        light = (await client.get("/web/api/freemodels/choices")).json()["tiers"][0]
        assert (light["id"], light["label"], light["available"]) == ("light", "Light · Qwen4", False)
        both = {"id": "heavy", "display_name": "Heavy", "available": False}
        service.models = lambda: httpx.Response(200, json={"data": [*MODELS["data"], both]})
        tiers(haiku="freerouter-qwen4", opus="light")  # one swap only, as in the relay
        heavy = (await client.get("/web/api/freemodels/choices")).json()["tiers"][1]
        assert (heavy["label"], heavy["available"]) == ("Heavy · Light", True)
        tiers(haiku="freerouter-gone")
        light = (await client.get("/web/api/freemodels/choices")).json()["tiers"][0]
        assert (light["label"], light["available"]) == ("Light · freerouter-gone", False)
    run(service, tmp_path, check)


def test_manager_shows_a_route_only_on_its_session(tmp_path):
    from collections import deque

    from src.ui.sessions.active_session import ActiveSession
    from src.ui.sessions.session import Session

    manager = build_app(tmp_path).state.freemodels.news.listeners[0].__self__

    def active(provider, claude_id):
        session = Session(id=claude_id + "-web", title="", cwd="", provider=provider, model="", effort="",
                          permission_mode="", state="idle", created=0, last_activity=0, cost_usd=0,
                          claude_session_id=claude_id)
        return ActiveSession(session=session, ring=deque(maxlen=10))

    mine, other = active("freemodels", "c-1"), active("freemodels", "c-2")
    manager._sessions = {"a": mine, "b": other}
    manager.freemodels_route("c-1", {"source": "FreeLLMAPI", "model": "m/x", "answered": False})
    for rate in (40.0, None, 50.0):
        manager.freemodels_route("c-1", {"source": "FreeLLMAPI", "model": "m/x", "answered": True, "tokens_per_s": rate,
                                         "input_tokens": 1000, "output_tokens": 20})
    assert [(e["type"], e["model"], e.get("tokens_per_s")) for e in mine.ring] == [
        ("route", "m/x", None), ("speed", "m/x", 40.0), ("speed", "m/x", 50.0)]
    assert mine.worked == [{"source": "FreeLLMAPI", "model": "m/x", "tokens_per_s": 45.0, "samples": 2, "min": 40.0, "max": 50.0,
                            "input_tokens": 3000, "output_tokens": 60}]
    assert not other.ring and not other.worked
