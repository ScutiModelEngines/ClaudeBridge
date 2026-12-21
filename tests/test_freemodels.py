import asyncio
import json
import time

import httpx
import pytest

from src.app import build_app
from src import freemodels
from src.errors import BridgeError
from src.mcp_servers import router_settings


MODEL = "provider/google/gemini-4-neon:free"
ROUTE = {"router": "omniroute", "model_id": MODEL, "upstream_id": "provider"}
API = "/web/api/freemodels"
CHAT = "/freemodels/v1/messages"
UI = {"X-Bridge-UI": "1"}


def sse(*choices):
    frames = [f"data: {json.dumps({'choices': [choice]})}\n\n" for choice in choices]
    return httpx.Response(200, text="".join(frames) + "data: [DONE]\n\n",
                          headers={"content-type": "text/event-stream"})


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    router = router_settings.Router("omniroute", "https://router.invalid", "mock-key")
    monkeypatch.setattr(router_settings, "load", lambda **_: [router])
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    calls = []
    replies = []

    def upstream(request):
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": MODEL, "owned_by": "provider"}]})
        assert request.url.path == "/v1/chat/completions"
        calls.append(json.loads(request.content))
        reply = replies.pop(0)
        return reply(calls[-1]) if callable(reply) else reply

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))
    return app, calls, replies


def test_stream_ignores_empty_choices_before_tool_call():
    from src.freemodels_protocol import ChatStream

    stream = ChatStream("m", new_tool_id=lambda call_id: call_id)
    stream.feed({"id": "x", "choices": [], "usage": None})
    stream.feed({"choices": [{"index": 0, "finish_reason": "tool_calls", "delta": {
        "role": "assistant", "tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                             "function": {"name": "probe", "arguments": "{}"}}]}}]})
    stream.finish()
    result = stream.result()
    assert result["stop_reason"] == "tool_use"
    assert result["content"][0]["name"] == "probe"


def test_learning_and_smart_streaming_tool_round_trip(bridge):
    app, calls, replies = bridge

    def tool(name, args):
        return sse({"index": 0, "delta": {"tool_calls": [{"index": 0, "id": "call_router",
                    "type": "function", "function": {"name": name, "arguments": args}}]},
                    "finish_reason": "tool_calls"})

    def answer(text):
        return sse({"index": 0, "delta": {"content": text}, "finish_reason": "stop"})

    def probe_result(request):
        return answer(request["messages"][-1]["content"])

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            report = {"router": "omniroute", "csv": f"id,status,tools,free\n{MODEL},ok,yes,yes\n"}
            preview = await client.post(f"{API}/import/preview", json=report, headers=UI)
            assert preview.status_code == 200, preview.text
            assert preview.json()["catalog"] >= 1
            response = await client.post(f"{API}/import", json={"preview_id": preview.json()["preview_id"]}, headers=UI)
            assert response.json() == {"matching": 1, "unmatched": 0, "invalid": 0}
            assert not calls
            assert not any(tier["available"] for tier in (await client.get(API)).json()["tiers"])

            evidence = {**ROUTE, "tier": "light", "free_verified_until": time.time() + 600}
            assert (await client.put(f"{API}/evidence", json=evidence)).status_code == 403
            response = await client.put(f"{API}/evidence", json=evidence, headers=UI)
            assert response.status_code == 200, response.text
            selected = {"routes": [ROUTE], "max_requests": 2, "timeout_seconds": 5}
            preview = await client.post(f"{API}/benchmark/preview", json=selected, headers=UI)
            assert preview.json()["eligible"], preview.text
            replies.extend([tool("freemodels_probe", '{"value":"mock"}'), probe_result])
            response = await client.post(f"{API}/benchmark", json={"preview_id": preview.json()["preview_id"]}, headers=UI)
            run = app.state.freemodels._runs[response.json()["id"]]
            await asyncio.wait_for(asyncio.shield(run.task), timeout=5)
            status = (await client.get(f"{API}/benchmark/{run.id}")).json()
            assert status["state"] == "completed" and status["attempted"] == 2, status
            state = (await client.get(API)).json()
            assert [tier["available"] for tier in state["tiers"]] == [False, False, False, True]
            extreme = state["tiers"][3]
            assert len(extreme["routes"]) == 1
            route = extreme["routes"][0]
            assert (route["router"], route["model_id"], route["upstream_id"], route["pricing"], route["assumed"]) == (
                "omniroute", MODEL, "provider", "verified", False)
            assert route["recent_success_rate"] == 1.0
            assert route["median_latency_ms"] is not None and route["median_latency_ms"] >= 0
            assert len(state["strategy"]) >= 4 and "Verified-free routes" in state["strategy"][1]
            assert len(state["named_strategy"]) >= 4 and "exact routes" in state["named_strategy"][0]
            named_state = {row["label"]: row for row in state["named_models"]}
            gemini = named_state["Gemini Neon"]
            assert gemini["available"] and gemini["routes"][0]["status"] == "Ready"
            assert [(r["router"], r["model_id"], r["assumed"]) for r in gemini["smart_routes"]] == [
                ("omniroute", MODEL, False)]
            assert named_state["Qwen4"]["smart_routes"] == []

            models = {row["id"]: row for row in (await client.get(API)).json()["models"]}
            assert models["freemodels-gemini-4-neon"]["available"]
            assert not models["freemodels-minimax-m4"]["available"]
            providers = (await client.get("/web/api/providers")).json()
            free = providers[0]
            assert free["id"] == "freemodels"
            assert "freemodels-minimax-m4" in free["unavailable_models"]
            assert "freemodels-gemini-4-neon" not in free["unavailable_models"]
            replies.extend([tool("check", "{}"), answer("verified")])
            body = {"model": "freemodels-gemini-4-neon", "max_tokens": 64, "stream": True,
                    "messages": [{"role": "user", "content": "Call check"}],
                    "tools": [{"name": "check", "input_schema": {"type": "object"}}]}
            scope = {"x-claude-code-session-id": "session-one"}
            response = await client.post(CHAT, json=body, headers=scope)
            assert response.status_code == 200, response.text
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            block = next(event["content_block"] for event in events if event.get("content_block", {}).get("type") == "tool_use")
            assert block["id"] != "call_router"
            body["messages"].extend([{"role": "assistant", "content": [block]}, {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": block["id"], "content": "mock result"}]}])
            missing = await client.post(CHAT, json=body, headers={"x-claude-code-session-id": "session-two"})
            assert missing.status_code == 400 and len(calls) == 3
            response = await client.post(CHAT, json=body, headers=scope)
            assert response.status_code == 200 and "verified" in response.text
            assert calls[-1]["messages"][-1]["tool_call_id"] == "call_router"
            assert all(call["model"] == MODEL for call in calls)

            replies.append(httpx.Response(429, json={"error": {"code": "rate_limit"}}, headers={"retry-after": "60"}))
            body["messages"] = body["messages"][:1]
            limited = await client.post(CHAT, json=body, headers=scope)
            assert limited.status_code == 429 and limited.headers["x-should-retry"] == "false"
            unavailable = await client.post(CHAT, json=body, headers=scope)
            assert unavailable.status_code == 503 and len(calls) == 5
            assert not freemodels._rate_error("omniroute", time.time() + 5).final
            assert freemodels._rate_error("omniroute", time.time() + 120).final

    asyncio.run(check())


def test_limit_fails_over_to_next_route_skipping_same_upstream(tmp_path, monkeypatch):
    from src.freemodels_registry import RouteKey

    shared = "shared/google/gemini-4-neon:free"
    alternate = "other/google/gemini-4-neon:free"
    different = "other/google/gemini-4-neon-preview:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://omni.invalid", "mock-key"),
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key"),
    ])
    calls = []

    def upstream(request):
        host = request.url.host
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            ids = [shared] if host == "omni.invalid" else [shared, alternate, different]
            return httpx.Response(200, json={"data": [
                {"id": model, "upstream_id": model.split("/")[0], "tier": "light", "free": True}
                for model in ids]})
        assert request.url.path == "/v1/chat/completions"
        calls.append((host, json.loads(request.content)["model"]))
        if host == "omni.invalid":
            return httpx.Response(429, json={"error": {"code": "rate_limit"}}, headers={"retry-after": "60"})
        return sse({"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        registry = app.state.freemodels.registry
        for router, model, latency in [("omniroute", shared, 2), ("freellmapi", shared, 3),
                                       ("freellmapi", alternate, 4), ("freellmapi", different, 1)]:
            await registry.record_probe(RouteKey(router, model, model.split("/")[0]), passed=True,
                                        first_ms=latency, total_ms=latency)
        body = {"model": "freemodels-gemini-4-neon", "max_tokens": 64,
                "messages": [{"role": "user", "content": "Hello"}]}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            assert (await client.post(CHAT, json=body)).status_code == 200
            assert calls == [("omni.invalid", shared), ("free.invalid", alternate)]
            state = (await client.get(API)).json()
            rows = state["candidates"]
            assert next(row for row in rows if row["router"] == "freellmapi" and row["model_id"] == shared)["cooled"]
            named = next(row for row in state["named_models"] if row["label"] == "Gemini Neon")
            assert named["available"]
            assert {(route["router"], route["model_id"]): route["status"] for route in named["routes"]} == {
                ("omniroute", shared): "In cooldown",
                ("freellmapi", shared): "In cooldown",
                ("freellmapi", alternate): "Ready",
            }
            assert (await client.post(CHAT, json=body)).status_code == 200
            assert calls == [("omni.invalid", shared), ("free.invalid", alternate), ("free.invalid", alternate)]

    asyncio.run(check())


def test_route_rejection_fails_over_to_next_route(tmp_path, monkeypatch):
    from src.freemodels_registry import RouteKey

    shared = "shared/google/gemini-4-neon:free"
    alternate = "other/google/gemini-4-neon:free"
    different = "other/google/gemini-4-neon-preview:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://omni.invalid", "mock-key"),
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key"),
    ])
    calls = []

    def upstream(request):
        host = request.url.host
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            ids = [shared] if host == "omni.invalid" else [shared, alternate, different]
            return httpx.Response(200, json={"data": [
                {"id": model, "upstream_id": model.split("/")[0], "tier": "light", "free": True}
                for model in ids]})
        assert request.url.path == "/v1/chat/completions"
        calls.append((host, json.loads(request.content)["model"]))
        if host == "omni.invalid":
            return httpx.Response(400, json={"error": {"code": "bad_request"}})
        return sse({"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        registry = app.state.freemodels.registry
        for router, model, latency in [("omniroute", shared, 2), ("freellmapi", shared, 3),
                                       ("freellmapi", alternate, 4), ("freellmapi", different, 1)]:
            await registry.record_probe(RouteKey(router, model, model.split("/")[0]), passed=True,
                                        first_ms=latency, total_ms=latency)
        body = {"model": "freemodels-gemini-4-neon", "max_tokens": 64,
                "messages": [{"role": "user", "content": "Hello"}]}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            assert (await client.post(CHAT, json=body)).status_code == 200
            assert calls == [("omni.invalid", shared), ("free.invalid", alternate)]

    asyncio.run(check())




def test_route_that_rejected_a_big_prompt_ranks_last_for_big_prompts(tmp_path, monkeypatch):
    from src.freemodels_registry import RouteKey

    shared = "shared/google/gemini-4-neon:free"
    alternate = "other/google/gemini-4-neon:free"
    different = "other/google/gemini-4-neon-preview:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://omni.invalid", "mock-key"),
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key"),
    ])
    calls = []

    def upstream(request):
        host = request.url.host
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            ids = [shared] if host == "omni.invalid" else [shared, alternate, different]
            return httpx.Response(200, json={"data": [
                {"id": model, "upstream_id": model.split("/")[0], "tier": "light", "free": True}
                for model in ids]})
        assert request.url.path == "/v1/chat/completions"
        calls.append((host, json.loads(request.content)["model"]))
        if host == "omni.invalid":
            return httpx.Response(400, json={"error": {"code": "context_length_exceeded"}})
        return sse({"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        registry = app.state.freemodels.registry
        for router, model, latency in [("omniroute", shared, 2), ("freellmapi", shared, 3),
                                       ("freellmapi", alternate, 4), ("freellmapi", different, 1)]:
            await registry.record_probe(RouteKey(router, model, model.split("/")[0]), passed=True,
                                        first_ms=latency, total_ms=latency)
        body = {"model": "freemodels-gemini-4-neon", "max_tokens": 64,
                "messages": [{"role": "user", "content": "Hello"}]}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            body["messages"][0]["content"] = "x" * 4000
            assert (await client.post(CHAT, json=body)).status_code == 200
            assert calls == [("omni.invalid", shared), ("free.invalid", shared)]
            assert (await client.post(CHAT, json=body)).status_code == 200
            assert [host for host, _ in calls[2:]] == ["free.invalid"]  # the route that rejected it is not tried again

    asyncio.run(check())






def test_slow_route_is_skipped_after_attempt_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(freemodels, "ATTEMPT_TIMEOUT", 0.2)
    from src.freemodels_registry import RouteKey

    shared = "shared/google/gemini-4-neon:free"
    alternate = "other/google/gemini-4-neon:free"
    different = "other/google/gemini-4-neon-preview:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://omni.invalid", "mock-key"),
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key"),
    ])
    calls = []

    async def upstream(request):
        host = request.url.host
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            ids = [shared] if host == "omni.invalid" else [shared, alternate, different]
            return httpx.Response(200, json={"data": [
                {"id": model, "upstream_id": model.split("/")[0], "tier": "light", "free": True}
                for model in ids]})
        assert request.url.path == "/v1/chat/completions"
        calls.append((host, json.loads(request.content)["model"]))
        if host == "omni.invalid":
            await asyncio.sleep(2)
            return httpx.Response(200)
        return sse({"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        registry = app.state.freemodels.registry
        for router, model, latency in [("omniroute", shared, 2), ("freellmapi", shared, 3),
                                       ("freellmapi", alternate, 4), ("freellmapi", different, 1)]:
            await registry.record_probe(RouteKey(router, model, model.split("/")[0]), passed=True,
                                        first_ms=latency, total_ms=latency)
        body = {"model": "freemodels-gemini-4-neon", "max_tokens": 64,
                "messages": [{"role": "user", "content": "Hello"}]}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            assert (await client.post(CHAT, json=body)).status_code == 200
            assert calls == [("omni.invalid", shared), ("free.invalid", alternate)]

    asyncio.run(check())






def test_catalog_preview_and_assumed_free_smart_opt_in(tmp_path, monkeypatch):
    catalog = {
        "openrouter/org/free:free": {"tier": "light"},
        "openrouter/org/paid": {"tier": "light"},
        "other/org/unknown": {"tier": "standard"},
    }
    free_catalog = {}
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key"),
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key"),
    ])
    calls = []
    limit_next = []

    def upstream(request):
        if request.url.host == "openrouter.ai":
            assert "authorization" not in request.headers and not request.url.query
            return httpx.Response(200, json={"data": [
                {"id": "org/free:free", "pricing": {"prompt": "0", "completion": "0"}},
                {"id": "org/paid", "pricing": {"prompt": "0.01", "completion": "0.01"}},
            ]})
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            entries = free_catalog if request.url.host == "free.invalid" else catalog
            return httpx.Response(200, json={"data": [{"id": model, **fields} for model, fields in entries.items()]})
        payload = json.loads(request.content)
        assert request.url.path == "/v1/chat/completions"
        calls.append(payload["model"])
        if limit_next:
            limit_next.pop()
            return httpx.Response(429, json={"error": {"code": "rate_limit"}}, headers={"retry-after": "1"})
        last = payload["messages"][-1]
        if last["role"] == "tool":
            return sse({"index": 0, "delta": {"content": last["content"]}, "finish_reason": "stop"})
        return sse({"index": 0, "finish_reason": "tool_calls", "delta": {"tool_calls": [{
            "index": 0, "id": "call_probe", "type": "function",
            "function": {"name": "freemodels_probe", "arguments": '{"value":"mock"}'},
        }]}})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def preview(**options):
                response = await client.post(f"{API}/benchmark/preview", headers=UI, json={
                    "max_requests": 4, "timeout_seconds": 5, **options})
                assert response.is_success, response.text
                return response.json()

            async def run(report):
                response = await client.post(f"{API}/benchmark", headers=UI, json={"preview_id": report["preview_id"]})
                assert response.is_success, response.text
                await asyncio.wait_for(app.state.freemodels._runs[response.json()["id"]].task, timeout=5)
                return {tier["label"] for tier in (await client.get(API)).json()["tiers"] if tier["available"]}

            initial = await preview()
            assert [r["model_id"] for r in initial["eligible"]] == ["openrouter/org/free:free"]
            assert initial["eligible"][0]["pricing_source"].startswith("https://openrouter.ai/")
            assert {r["reason"] for r in initial["excluded"]} == {"Route is paid.", "Pricing unverified."}
            assert not calls
            assert await run(await preview(include_assumed=True)) == {"Light"}
            report = await preview(include_assumed=True, allow_assumed_smart=True)
            assert [r["pricing"] for r in report["eligible"]] == ["assumed"]
            assert await run(report) == {"Light", "Standard"}
            catalog["other/org/unknown"]["free"] = False
            assert not next(r for r in (await client.get(API)).json()["tiers"] if r["label"] == "Standard")["available"]
            assert sorted(calls) == ["openrouter/org/free:free"] * 2 + ["other/org/unknown"] * 4

            full = await preview(max_requests=None)
            assert [r["model_id"] for r in full["eligible"]] == ["openrouter/org/free:free"]
            limit_next.append(True)
            assert await run(full) == {"Light"}
            assert calls[6:] == ["openrouter/org/free:free"] * 3

            catalog["other/org/unassigned"] = {"free": True}
            free_catalog["gemini-4-neon"] = {"owned_by": "gateway", "tier": "heavy"}
            free_catalog["paid-model"] = {"owned_by": "gateway", "free": False}
            free_catalog["alias"] = {"alias_of": "gemini-4-neon"}
            def gemini_status(plan):
                return next(row["status"] for row in plan["coverage"] if row["id"] == "freemodels-gemini-4-neon")

            default = await preview()
            assert [row["model_id"] for row in default["eligible"]] == ["other/org/unassigned"]
            assert gemini_status(default) == "Found in catalog; exact model not verified"
            limited = await preview(max_requests=2, include_assumed=True, allow_assumed_smart=True)
            assert gemini_status(limited) == "Benchmark deferred by request budget; exact model not verified"
            plan = await preview(include_assumed=True, allow_assumed_smart=True)
            assert gemini_status(plan) == "Benchmark scheduled; exact model not verified"
            assert {r["model_id"] for r in plan["eligible"] if r["benchmark_only"]} == {
                "other/org/unassigned", "gemini-4-neon"}
            assert {r["model_id"] for r in plan["excluded"]} >= {"alias", "paid-model"}
            assert await run(plan) == {"Light"}
            assert sorted(calls[9:]) == ["gemini-4-neon"] * 2 + ["other/org/unassigned"] * 2
            catalog["other/org/unassigned"]["tier"] = "extreme"
            state = (await client.get(API)).json()
            assert not next(row for row in state["tiers"] if row["label"] == "Extreme")["available"]
            assert not next(row for row in state["models"] if row["label"] == "Gemini Neon")["available"]
            named = {row["label"]: row for row in state["named_models"]}
            assert not named["Gemini Neon"]["available"]
            assert named["Gemini Neon"]["routes"] == [{
                "router": "freellmapi", "model_id": "gemini-4-neon", "status": "Exact model not verified",
            }]
            assert named["Qwen4"]["routes"] == []
            assert named["Gemini Neon"]["smart_routes"] == []
            assert named["Qwen4"]["smart_routes"] == []
            assert len(state["named_strategy"]) >= 4
            assert not ({tier["label"] for tier in state["tiers"]} & named.keys())

    asyncio.run(check())


def test_routing_plan_covers_picker_choices_before_filling_the_batch(tmp_path, monkeypatch):
    catalog = [{"id": f"gateway/org/a-standard-{i}", "tier": "standard", "free": True} for i in range(6)]
    catalog += [
        {"id": "gateway/org/b-light", "tier": "light", "free": True},
        {"id": "gateway/qwen/qwen4", "tier": "heavy", "free": True},
        {"id": "gateway/org/extreme-paid", "tier": "extreme", "free": False},
    ]
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])

    def upstream(request):
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        assert request.method == "GET" and request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": catalog})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            response = await client.post(f"{API}/benchmark/preview", headers=UI, json={
                "max_requests": 7, "timeout_seconds": 5})
            assert response.is_success, response.text
            plan = response.json()
            assert [route["model_id"] for route in plan["eligible"]] == [
                "gateway/qwen/qwen4", "gateway/org/a-standard-0", "gateway/org/b-light"]
            assert plan["deferred"] == 5
            assert plan["max_generation_requests"] == 6
            by_label = {row["label"]: row for row in plan["coverage"]}
            for label in ("Light", "Standard", "Heavy", "Qwen4"):
                assert by_label[label]["status"] == "Test scheduled"
            assert by_label["Standard"]["deferred"] == 5
            assert by_label["Extreme"]["reasons"] == ["Route is paid."]
            assert by_label["Qwen4 Max"]["status"] == "Not listed in available catalogs"

            response = await client.post(f"{API}/benchmark/preview", headers=UI, json={"timeout_seconds": 5})
            assert response.is_success, response.text
            full = response.json()
            assert full["full_sweep"] and full["deferred"] == 0
            assert len(full["eligible"]) == 8
            assert full["max_generation_requests"] == 32

    asyncio.run(check())


def test_benchmark_preview_exposes_but_blocks_disabled_catalog_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://omni.invalid", "mock-key"),
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key"),
    ])
    requests = []

    def upstream(request):
        requests.append((request.method, request.url.host, request.url.path, dict(request.url.params)))
        assert request.method == "GET"
        host = request.url.host
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if host == "omni.invalid" and request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": "openrouter/org/active:free", "owned_by": "openrouter", "tier": "light", "free": True}]})
        if host == "omni.invalid" and request.url.path == "/api/models/catalog":
            assert request.url.params.get("includeHidden") == "1"
            return httpx.Response(200, json={"catalog": {"openrouter": {"models": [
                {"id": "openrouter/org/active:free", "type": "chat", "free": True, "tier": "light"},
                {"id": "openrouter/org/hidden:free", "type": "chat", "free": True, "tier": "light", "hidden": True},
                {"id": "openrouter/org/image", "type": "image"},
            ]}}})
        if host == "free.invalid" and request.url.path == "/v1/models":
            active = {"id": "groq/active-model", "owned_by": "groq", "tier": "light", "free": True}
            if request.url.params.get("available") == "true":
                return httpx.Response(200, json={"data": [active]})
            assert request.url.params.get("available") == "false"
            return httpx.Response(200, json={"data": [
                active, {**active, "id": "groq/disabled-model", "available": False}]})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            response = await client.post(f"{API}/benchmark/preview", headers=UI, json={
                "timeout_seconds": 5, "include_assumed": True, "allow_assumed_smart": True})
            assert response.is_success, response.text
            plan = response.json()
            assert {row["model_id"] for row in plan["eligible"]} == {
                "openrouter/org/active:free", "groq/active-model"}
            blocked = "Blocked by router settings. Enable the route in its service to test it."
            assert {row["model_id"]: row["reason"] for row in plan["excluded"]} == {
                "openrouter/org/hidden:free": blocked, "groq/disabled-model": blocked}
            assert all("chat/completions" not in path for _, _, path, _ in requests)
            state = (await client.get(API)).json()
            assert {row["model_id"] for row in state["candidates"]} == {
                "openrouter/org/active:free", "groq/active-model"}

    asyncio.run(check())


def test_full_sweep_requeues_a_rate_limited_route_at_the_end(tmp_path, monkeypatch):
    first = "gateway/org/a:free"
    second = "gateway/org/b:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])
    calls = []

    def upstream(request):
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": model, "owned_by": "gateway", "tier": "light", "free": True}
                for model in (first, second)]})
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        calls.append(payload["model"])
        if payload["model"] == first:
            return httpx.Response(429, json={"error": {"code": "rate_limit"}}, headers={"retry-after": "1"})
        last = payload["messages"][-1]
        if last["role"] == "tool":
            return sse({"index": 0, "delta": {"content": last["content"]}, "finish_reason": "stop"})
        return sse({"index": 0, "finish_reason": "tool_calls", "delta": {"tool_calls": [{
            "index": 0, "id": "call_probe", "type": "function",
            "function": {"name": "freemodels_probe", "arguments": '{"value":"mock"}'},
        }]}})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            preview = await client.post(f"{API}/benchmark/preview", headers=UI,
                                        json={"max_requests": None, "timeout_seconds": 5})
            assert preview.is_success, preview.text
            plan = preview.json()
            assert [row["model_id"] for row in plan["eligible"]] == [first, second]
            started = await client.post(f"{API}/benchmark", headers=UI,
                                        json={"preview_id": plan["preview_id"]})
            assert started.is_success, started.text
            run = app.state.freemodels._runs[started.json()["id"]]
            await asyncio.wait_for(run.task, timeout=15)
            snapshot = (await client.get(f"{API}/benchmark/{run.id}")).json()
            assert snapshot["state"] == "completed", snapshot
            assert calls == [first, second, second, first], calls
            assert [(row["model_id"], row["rate_limited"], row["passed"], row["requeued"])
                    for row in snapshot["results"]] == [
                (first, True, False, True), (second, False, True, False), (first, True, False, False)]

    asyncio.run(check())


def test_benchmark_runs_different_connections_in_parallel(tmp_path, monkeypatch):
    models = [(f"provider{i}/org/model-{i}:free", f"provider{i}") for i in range(6)]
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])
    active = 0
    max_active = 0

    async def upstream(request):
        nonlocal active, max_active
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": model, "owned_by": owner, "tier": "light", "free": True}
                for model, owner in models]})
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        active += 1
        max_active = max(max_active, active)
        try:
            await asyncio.sleep(0.15)
            last = payload["messages"][-1]
            if last["role"] == "tool":
                return sse({"index": 0, "delta": {"content": last["content"]}, "finish_reason": "stop"})
            return sse({"index": 0, "finish_reason": "tool_calls", "delta": {"tool_calls": [{
                "index": 0, "id": "call_probe", "type": "function",
                "function": {"name": "freemodels_probe", "arguments": '{"value":"mock"}'},
            }]}})
        finally:
            active -= 1

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            bad = await client.post(f"{API}/benchmark/preview", headers=UI,
                                    json={"max_requests": None, "timeout_seconds": 5, "parallel": 17})
            assert bad.status_code == 400
            preview = await client.post(f"{API}/benchmark/preview", headers=UI,
                                        json={"max_requests": None, "timeout_seconds": 5, "parallel": 6})
            assert preview.is_success, preview.text
            plan = preview.json()
            assert plan["parallel"] == 6 and len(plan["eligible"]) == len(models)
            started = await client.post(f"{API}/benchmark", headers=UI,
                                        json={"preview_id": plan["preview_id"]})
            assert started.is_success, started.text
            run = app.state.freemodels._runs[started.json()["id"]]
            await asyncio.wait_for(run.task, timeout=10)
            snapshot = (await client.get(f"{API}/benchmark/{run.id}")).json()
            assert snapshot["state"] == "completed" and snapshot["parallel"] == 6, snapshot
            assert max_active >= 5, max_active
            assert len(snapshot["results"]) == len(models)
            assert all(row["passed"] for row in snapshot["results"])

    asyncio.run(check())


def test_benchmark_requeues_a_timed_out_route_and_retries_it(tmp_path, monkeypatch):
    model = "provider/org/model:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])
    first_round = 0

    async def upstream(request):
        nonlocal first_round
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": model, "owned_by": "provider", "tier": "light", "free": True}]})
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        last = payload["messages"][-1]
        if last["role"] != "tool":
            first_round += 1
            if first_round == 1:
                await asyncio.sleep(1.2)
        else:
            return sse({"index": 0, "delta": {"content": last["content"]}, "finish_reason": "stop"})
        return sse({"index": 0, "finish_reason": "tool_calls", "delta": {"tool_calls": [{
            "index": 0, "id": "call_probe", "type": "function",
            "function": {"name": "freemodels_probe", "arguments": '{"value":"mock"}'},
        }]}})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            preview = await client.post(f"{API}/benchmark/preview", headers=UI,
                                        json={"max_requests": None, "timeout_seconds": 1})
            assert preview.is_success, preview.text
            plan = preview.json()
            assert [row["model_id"] for row in plan["eligible"]] == [model]
            started = await client.post(f"{API}/benchmark", headers=UI,
                                        json={"preview_id": plan["preview_id"]})
            assert started.is_success, started.text
            run = app.state.freemodels._runs[started.json()["id"]]
            await asyncio.wait_for(run.task, timeout=10)
            snapshot = (await client.get(f"{API}/benchmark/{run.id}")).json()
            assert snapshot["state"] == "completed", snapshot
            assert [(row["timed_out"], row["requeued"], row["passed"]) for row in snapshot["results"]] == [
                (True, True, False), (False, False, True)]
            assert snapshot["attempted"] == 3

    asyncio.run(check())


def test_import_feeds_verified_routes_into_smart_tiers_and_named_models(tmp_path, monkeypatch):
    model = "provider/google/gemini-4-neon:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])
    calls = []

    def upstream(request):
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/api/models/catalog":
            return httpx.Response(404)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": model, "owned_by": "provider", "free": True, "tier": "light"}]})
        calls.append(request.url.path)
        return httpx.Response(500)

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            csv = f"id,status,tools,free,seconds,combo\n{model},ok,yes,yes,1.5,light\n"
            preview = await client.post(f"{API}/import/preview", json={"router": "omniroute", "csv": csv}, headers=UI)
            assert preview.is_success and preview.json()["matching"] == 1, preview.text
            applied = await client.post(f"{API}/import", headers=UI,
                                        json={"preview_id": preview.json()["preview_id"]})
            assert applied.is_success and applied.json()["matching"] == 1, applied.text
            assert not calls
            state = (await client.get(API)).json()
            extreme = state["tiers"][3]
            assert extreme["available"] and len(extreme["routes"]) == 1
            assert not state["tiers"][0]["available"]
            route = extreme["routes"][0]
            assert (route["router"], route["model_id"], route["upstream_id"], route["assumed"],
                    route["recent_success_rate"], route["median_latency_ms"]) == (
                "omniroute", model, "provider", False, 1.0, 1500.0)
            named = {row["label"]: row for row in state["named_models"]}
            assert named["Gemini Neon"]["available"]
            assert [(row["router"], row["model_id"]) for row in named["Gemini Neon"]["smart_routes"]] == [
                ("omniroute", model)]
            assert named["Gemini Neon"]["routes"][0]["status"] == "Ready"

    asyncio.run(check())


def test_import_maps_custom_csv_ids_to_live_named_routes_and_tiers(tmp_path, monkeypatch):
    live = "googlegemini-4-neon"
    catalog_name = "google/gemini-4-neon"
    csv_id = "custom:google/gemini-4-neon#api.example-v1"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key")])
    calls = []

    def upstream(request):
        assert request.method == "GET"
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": live, "name": catalog_name, "owned_by": "gateway", "available": True}]})
        calls.append(request.url.path)
        return httpx.Response(500)

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))
    csv = f"id,status,tools,free,seconds,combo\n{csv_id},ok,yes,likely,1.2,light\n"

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def import_csv(options):
                preview = await client.post(f"{API}/import/preview", json={
                    "router": "freellmapi", "csv": csv, **options}, headers=UI)
                assert preview.is_success and preview.json()["matching"] == 1, preview.text
                applied = await client.post(f"{API}/import", headers=UI,
                                            json={"preview_id": preview.json()["preview_id"]})
                assert applied.is_success and applied.json()["matching"] == 1, applied.text
                return (await client.get(API)).json()

            state = await import_csv({})
            named = {row["label"]: row for row in state["named_models"]}
            assert not named["Gemini Neon"]["available"] and not state["tiers"][3]["available"]
            state = await import_csv({"allow_assumed_smart": True})
            named = {row["label"]: row for row in state["named_models"]}
            assert named["Gemini Neon"]["available"] and state["tiers"][3]["available"]
            assert not state["tiers"][0]["available"]
            assert [(row["router"], row["model_id"], row["assumed"])
                    for row in named["Gemini Neon"]["smart_routes"]] == [("freellmapi", live, True)]
            assert named["Gemini Neon"]["routes"] == [{
                "router": "freellmapi", "model_id": live, "status": "Ready",
            }]
            assert any(row["model_id"] == live for row in state["tiers"][3]["routes"])
            assert state["sources"] == [{"router": "freellmapi", "available": 1, "disabled": 0}]
            # The assumed-free opt-in has no 24-hour timer (the probe window is 7 days).
            real = time.time
            monkeypatch.setattr(time, "time", lambda: real() + 3 * 24 * 3600)
            assert (await client.get(API)).json()["tiers"][3]["available"]
            monkeypatch.setattr(time, "time", real)
            from src.freemodels_registry import RouteKey
            await app.state.freemodels.registry.cooldown(
                RouteKey("freellmapi", live, "gateway"), until=time.time() + 600)
            state = (await client.get(API)).json()
            assert not state["tiers"][3]["available"]
            cooling = next(row for row in state["tiers"][3]["routes"] if row["model_id"] == live)
            assert cooling["cooled"] is True and cooling["cooldown_until"] > time.time()
            named = {row["label"]: row for row in state["named_models"]}
            assert not named["Gemini Neon"]["available"]
            assert named["Gemini Neon"]["routes"] == [{
                "router": "freellmapi", "model_id": live, "status": "In cooldown",
            }]
            assert named["Gemini Neon"]["smart_routes"][0]["cooled"] is True
            assert not calls

    asyncio.run(check())


def test_freellmapi_cooldown_only_blocks_the_limited_model(tmp_path, monkeypatch):
    from src.freemodels_registry import RouteKey
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("freellmapi", "https://free.invalid", "mock-key")])

    def upstream(request):
        assert request.method == "GET" and request.url.path == "/v1/models"
        return httpx.Response(200, json={"data": [
            {"id": "model-a", "owned_by": "freellmapi", "available": True},
            {"id": "model-b", "owned_by": "freellmapi", "available": True}]})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        await app.state.freemodels.registry.cooldown(
            RouteKey("freellmapi", "model-a", "freellmapi"), until=time.time() + 600)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            rows = {row["model_id"]: row for row in (await client.get(API)).json()["candidates"]}
        assert rows["model-a"]["cooled"] and not rows["model-b"]["cooled"]

    asyncio.run(check())


def test_one_route_limit_rests_its_upstream_siblings_at_most_an_hour(tmp_path, monkeypatch):
    from src.freemodels_registry import SIBLING_COOLDOWN_CAP, RouteKey
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])
    app = build_app(tmp_path, transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"data": []})))

    async def check():
        registry = app.state.freemodels.registry
        now = time.time()
        await registry.cooldown(RouteKey("omniroute", "xkiro/model-a", "xkiro"), until=now + 86400)
        cooldowns = (await registry._snapshot())["cooldowns"]
        assert cooldowns["route:omniroute:xkiro:xkiro/model-a"] == now + 86400
        assert cooldowns["upstream:omniroute:xkiro"] <= time.time() + SIBLING_COOLDOWN_CAP

    asyncio.run(check())


def test_freemodels_choices_endpoint_reuses_discovery(tmp_path, monkeypatch):
    router = router_settings.Router("omniroute", "https://router.invalid", "mock-key")
    monkeypatch.setattr(router_settings, "load", lambda **_: [router])
    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    seen = []

    def upstream(request):
        seen.append(request.url.path)
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": MODEL, "owned_by": "provider"}]})
        return httpx.Response(404)

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            first = await client.get("/web/api/freemodels/choices")
            assert first.status_code == 200
            body = first.json()
            assert len(body["models"]) == 17 and len(body["tiers"]) == 4
            assert [row["id"] for row in body["models"][:4]] == [
                "freemodels-extreme", "freemodels-heavy", "freemodels-standard", "freemodels-light"]
            assert any(row["id"] == "freemodels-gemini-4-neon" and not row["available"] for row in body["models"])
            requests = len(seen)
            assert requests > 0
            second = await client.get("/web/api/freemodels/choices")
            assert second.status_code == 200 and second.json() == body
            assert len(seen) == requests

            saved = await client.put("/web/api/connections/omniroute", json={"url": router.url}, headers=UI)
            assert saved.status_code == 200
            assert (await client.get(f"{API}/choices")).json() == body
            assert len(seen) == requests * 2

            removed = await client.delete("/web/api/connections/omniroute", headers=UI)
            assert removed.status_code == 204
            assert (await client.get(f"{API}/choices")).json() == body
            assert len(seen) == requests * 3

    asyncio.run(check())


def test_named_model_matches_verified_route_spellings_not_similar_releases():
    from src.freemodels_choices import NAMED, matches, named_tier

    assert matches("claude-opus-5-5", "omniroute", "gateway/anthropic/claude-opus-5.5:free", "heavy")
    assert matches("claude-opus-5-5", "freellmapi", "custom:anthropic/claude-opus-5-5#gateway", "extreme")
    assert not matches("claude-opus-5-5", "freellmapi", "claude-opus-5-5", "heavy")
    assert not matches("claude-opus-5-5", "omniroute", "gateway/anthropic/claude-opus-5", "heavy")
    assert not matches("qwen4", "omniroute", "gateway/qwen/qwen4-max", "heavy")
    assert "gpt-6-2-astra-pro" not in NAMED and "gpt-6-2-sol-pro" not in NAMED
    assert named_tier("googlegemini-4-neon", "google/gemini-4-neon") == "extreme"
    assert named_tier("openaigpt-6.3-astra", "openai/gpt-6.3-astra") == "extreme"
    assert named_tier("openaigpt-6.2-astra", "openai/gpt-6.2-astra") == "heavy"
    assert named_tier("openaigpt-6.2-sol", "openai/gpt-6.2-sol") == "standard"


def test_named_models_are_found_merged_pinned_and_ordered(tmp_path):
    from src.freemodels import FreeModels
    from src.freemodels_choices import catalog_name_choice, choice_label, choice_of_public, row_choice

    assert catalog_name_choice("openrouter/qwen/Qwen3-Coder:free") == catalog_name_choice("qwen3-coder") == "qwen3-coder"
    assert catalog_name_choice("groq/llama-3.3-70b") == catalog_name_choice("llama_3.3_70b") == "llama-3-3-70b"
    assert catalog_name_choice("light") is None and catalog_name_choice("12345") is None
    assert row_choice("custom:abc1", "google/gemini-4-neon") == "gemini-4-neon"
    assert choice_label("qwen3-coder-35b-a3b") == "Qwen3 Coder 35B A3B"
    assert choice_of_public("freemodels-qwen3-coder") == "qwen3-coder" and choice_of_public("freemodels-A b") is None

    def row(model_id, tier, ok):
        return {"router": "omniroute", "model_id": model_id, "tier": tier, "smart_eligible": ok,
                "catalog_name": None, "imported": False}

    rows = [row("openrouter/qwen/qwen3-coder:free", "heavy", True), row("qwen3-coder", "heavy", False),
            row("x/small-one", "light", True), row("y/big-one", "extreme", False)]
    ids = lambda models: [model["id"] for model in models]
    models = FreeModels._models_from_rows(rows, ["big-one"])
    assert ids(models)[:4] == ["freemodels-heavy", "freemodels-light", "freemodels-extreme", "freemodels-standard"]
    assert [m["id"] for m in models if m["group"] == 1] == ["freemodels-big-one"]
    unpinned = [m["id"] for m in models if m["group"] == 2]
    assert unpinned == ["freemodels-qwen3-coder", "freemodels-small-one"]
    assert ids(models).count("freemodels-qwen3-coder") == 1

    async def pins():
        service = FreeModels(tmp_path)
        assert "gemini-4-neon" in await service.pinned.get()
        assert "qwen3-coder" in await service.pinned.set("qwen3-coder", True)
        assert "qwen3-coder" in await FreeModels(tmp_path).pinned.get()
        assert "qwen3-coder" not in await service.pinned.set("qwen3-coder", False)

    asyncio.run(pins())


def test_opencode_source_is_free():
    from src import freemodels_registry as reg

    routes = reg._parse_catalog("opencode", {"data": [
        {"id": t, "owned_by": "opencode"} for t in ("light", "heavy", "opencode/big-pickle")]}, set())
    assert list(routes) == ["opencode/big-pickle"]
    assert routes["opencode/big-pickle"].free_state == "yes"


def test_benchmark_preview_limits_providers(bridge):
    app, _, _ = bridge

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def preview(**extra):
                return await client.post(f"{API}/benchmark/preview", headers=UI,
                                         json={"timeout_seconds": 5, "include_assumed": True, **extra})

            everything = (await preview()).json()["eligible"]
            assert everything
            assert (await preview(routers=["omniroute"])).json()["eligible"] == everything
            assert (await preview(routers=["openllm"])).json()["eligible"] == []
            assert (await preview(routers=[])).status_code == 400
            assert (await preview(routers=["nope"])).status_code == 400

    asyncio.run(check())


def test_openllm_and_freeclaudecode_sources():
    from src import freemodels_registry as reg
    from src.mcp_servers import router_settings

    assert {"freeclaudecode", "openllm", "ninerouter"} <= set(router_settings.SOURCES)
    rows = [{"id": "openllm/deepseek/deepseek-v4.1-flash", "owned_by": "deepseek"},
            {"id": "openllm/qwen/qwen3.7-plus"},
            {"id": "openllm/claude/paid", "pricing": {"prompt": "0.1", "completion": "0.2"}},
            {"id": "openllm/other/unlisted"}]
    llm = reg._parse_catalog("openllm", {"data": rows}, set())
    assert {r.upstream_id for r in llm.values()} == {"openllm"}
    assert [m for m, r in llm.items() if r.free_state == "yes"] == [
        "openllm/deepseek/deepseek-v4.1-flash", "openllm/qwen/qwen3.7-plus"]
    assert llm["openllm/claude/paid"].free_state == "no" and llm["openllm/other/unlisted"].free_state is None
    fcc = reg._parse_catalog("freeclaudecode", {"data": [{"id": "groq/llama-3.3-70b-versatile"}]}, set())
    route = fcc["groq/llama-3.3-70b-versatile"]
    assert (route.upstream_id, route.exact, route.free_state) == ("groq", True, None)
    nine = reg._parse_catalog("ninerouter", {"data": [{"id": "oc/big-pickle"}]}, set())["oc/big-pickle"]
    assert (nine.upstream_id, nine.exact, nine.free_state) == ("oc", True, None)


def test_routing_strategies_order_routes():
    from src.freemodels_choices import NAMED, NAMED_STRATEGIES, STRATEGY_TEXT, order_by_strategy, strategy_of

    inf = float("inf")
    # name: (success rate, first-token ms, last used, last answered)
    data = {"steady": (1.0, 900.0, 300.0, 300.0), "quick": (0.8, 200.0, 100.0, 100.0),
            "twin": (0.95, 1000.0, 50.0, 40.0), "new": (1.0, inf, 0.0, 0.0), "slow": (1.0, 9000.0, 10.0, 10.0)}
    order = lambda strategy: order_by_strategy(strategy, list(data), data.__getitem__)
    assert order("reliable") == ["steady", "slow", "new", "twin", "quick"]
    assert order("fastest") == ["quick", "steady", "twin", "slow", "new"]
    assert order("sticky")[0] == "steady"
    assert order("spread")[:2] == ["new", "slow"]
    # Balanced: the near-best band (steady, twin) takes turns, least recently used first; the rest follow in order.
    assert order("balanced")[:2] == ["twin", "steady"]
    assert order("balanced")[2:] == ["slow", "new", "quick"]
    assert order_by_strategy("balanced", [], data.__getitem__) == []
    assert strategy_of("heavy") == "balanced" and strategy_of("some-new-model") == "reliable"
    assert set(NAMED_STRATEGIES) == set(NAMED) and set(NAMED_STRATEGIES.values()) <= set(STRATEGY_TEXT)


def test_attempt_limit_follows_first_token_time(tmp_path):
    from src.freemodels_registry import RouteKey

    app = build_app(auth_dir=tmp_path)
    models = app.state.freemodels
    fast, slow, unknown = (RouteKey("omniroute", m, "p") for m in ("a", "b", "c"))
    models.registry._first_token_ms.update({fast: 500.0, slow: 20_000.0})
    assert models._attempt_limit(fast) == freemodels.MIN_ATTEMPT_TIMEOUT
    assert models._attempt_limit(slow) == freemodels.ATTEMPT_TIMEOUT
    assert models._attempt_limit(unknown) == freemodels.ATTEMPT_TIMEOUT
    assert models._attempt_limit(RouteKey("opencode", "x", "p")) == freemodels.TEXT_ONLY_ATTEMPT_TIMEOUT


def test_verified_import_renews_and_expired_assumed_is_reported(tmp_path, monkeypatch):
    from src import freemodels_registry as registry_module

    model = "provider/org/plain-model:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://router.invalid", "mock-key")])
    catalog = {"id": model, "owned_by": "provider", "free": True}

    def upstream(request):
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [catalog]})
        return httpx.Response(404)

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))
    real = time.time

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            csv = f"id,status,tools,free,seconds,combo\n{model},ok,yes,yes,1.5,light\n"
            preview = await client.post(f"{API}/import/preview", json={"router": "omniroute", "csv": csv}, headers=UI)
            assert (await client.post(f"{API}/import", headers=UI,
                                      json={"preview_id": preview.json()["preview_id"]})).is_success
            assert (await client.get(API)).json()["tiers"][0]["available"]
            # Two days later the catalog still says free: the imported light assignment renews itself.
            monkeypatch.setattr(registry_module.time, "time", lambda: real() + 2 * 24 * 3600)
            state = (await client.get(API)).json()
            assert state["tiers"][0]["available"] and state["expired_assignments"] == 0
            # Once the price is no longer verified the assignment stays expired, and the status says so.
            catalog.pop("free")
            state = (await client.get(API)).json()
            assert not state["tiers"][0]["available"] and state["expired_assignments"] == 1

    asyncio.run(check())


def test_session_route_is_reported_and_announced(tmp_path, monkeypatch):
    from src.freemodels_registry import RouteKey

    model = "provider/google/gemini-4-neon:free"
    monkeypatch.setattr(router_settings, "load", lambda **_: [
        router_settings.Router("omniroute", "https://omni.invalid", "mock-key")])

    def upstream(request):
        if request.url.path == "/api/combos":
            return httpx.Response(200, json={"combos": [], "total": 0})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [
                {"id": model, "upstream_id": "provider", "tier": "light", "free": True}]})
        return sse({"index": 0, "delta": {"content": "ok"}, "finish_reason": "stop"})

    app = build_app(tmp_path, transport=httpx.MockTransport(upstream))
    heard = []
    app.state.freemodels.route_listeners.append(
        lambda scope, info: heard.append((scope, info["source"], info["model"], info["answered"])))

    async def check():
        await app.state.freemodels.registry.record_probe(RouteKey("omniroute", model, "provider"), passed=True,
                                                         first_ms=5, total_ms=5)
        body = {"model": "freemodels-gemini-4-neon", "max_tokens": 64, "messages": [{"role": "user", "content": "Hi"}]}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            assert (await client.get("/freemodels/route?session=s-1")).json() == {"route": None, "answered": []}
            for _ in range(2):
                sent = await client.post(CHAT, json=body, headers={"x-claude-code-session-id": "s-1"})
                assert sent.status_code == 200, sent.text
            reply = (await client.get("/freemodels/route?session=s-1")).json()
            assert (reply["route"]["source"], reply["route"]["model"]) == ("OmniRoute", model)
            # Every answer is listed, so a turn's caller can enumerate all routes that worked since it began.
            assert [(item["source"], item["model"]) for item in reply["answered"]] == [("OmniRoute", model)] * 2
            assert (await client.get("/freemodels/route?session=../x")).json() == {"route": None, "answered": []}
        assert heard == [("s-1", "OmniRoute", model, False), ("s-1", "OmniRoute", model, True)] * 2

    asyncio.run(check())


def test_manager_shows_freemodels_route_only_on_its_session(tmp_path):
    app = build_app(tmp_path)
    manager = app.state.freemodels.route_listeners[0].__self__
    from src.ui.session_support import Session, _ActiveSession
    from collections import deque

    def active(provider, claude_id):
        session = Session(id=claude_id + "-web", title="", cwd="", provider=provider, model="", effort="",
                          permission_mode="", state="idle", created=0, last_activity=0, cost_usd=0,
                          claude_session_id=claude_id)
        return _ActiveSession(session=session, ring=deque(maxlen=10))

    mine, other = active("freemodels", "c-1"), active("freemodels", "c-2")
    manager._sessions = {"a": mine, "b": other}
    manager.freemodels_route("c-1", {"source": "FreeLLMAPI", "model": "m/x", "answered": True, "tokens_per_s": 42.0})
    assert [(e["type"], e["source"], e["model"], e["answered"], e["tokens_per_s"]) for e in mine.ring] == [
        ("route", "FreeLLMAPI", "m/x", True, 42.0)]
    assert not other.ring


def test_tokens_per_second_needs_usage_and_a_long_enough_stream():
    usage = {"usage": {"output_tokens": 300}}
    assert freemodels.tokens_per_second(usage, 1000, 4000) == 100.0
    assert freemodels.tokens_per_second({"usage": {"output_tokens": 0}}, 1000, 4000) is None  # router sent no usage
    assert freemodels.tokens_per_second(usage, 1000, 1200) is None  # whole-part stream
    assert freemodels.tokens_per_second(usage, None, 4000) is None


def test_freellmapi_admin_login_enables_a_disabled_model(tmp_path, monkeypatch):
    from src import freemodels_admin as admin

    monkeypatch.setenv("BRIDGE_AUTH_DIR", str(tmp_path))
    seen = []

    def upstream(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/api/auth/login":
            body = json.loads(request.content)
            return httpx.Response(200 if body["password"] == "secret" else 401, json={"token": "t"})
        if request.url.path == "/api/models" and request.method == "GET":
            return httpx.Response(200, json=[{"id": 7, "modelId": "m1", "enabled": False},
                                             {"id": 8, "modelId": "m2", "enabled": True}])
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(upstream)

    async def check():
        with pytest.raises(BridgeError):  # no login saved yet
            await admin.enable_model("https://f.invalid", "m1", transport=transport)
        admin.save_login("me@example.invalid", "secret")
        assert admin.has_login() and "secret" not in (tmp_path / "freellmapi-admin.json").read_text()
        assert await admin.enable_model("https://f.invalid", "m1", transport=transport) == "enabled"
        assert ("PATCH", "/api/models/7") in seen
        assert await admin.enable_model("https://f.invalid", "m2", transport=transport) == "already enabled"
        with pytest.raises(BridgeError):
            await admin.enable_model("https://f.invalid", "missing", transport=transport)
        admin.save_login("me@example.invalid", "wrong")
        with pytest.raises(BridgeError):
            await admin.enable_model("https://f.invalid", "m1", transport=transport)

    asyncio.run(check())
