import asyncio
import json

import httpx
import pytest

from src.opening import Opening
from src.sse import sse_events, with_idle_ticks
from tests.bridge_calls import OK, REQUEST, post


def test_401_refreshes_and_retries_once(tmp_path):
    tokens = []

    def handler(request):
        if request.url.host == "auth.openai.com":
            return httpx.Response(200, json={"access_token": "renewed"})
        tokens.append(request.headers["authorization"])
        return httpx.Response(401) if len(tokens) == 1 else httpx.Response(200, content=OK)

    assert post(tmp_path, handler).status_code == 200
    assert len(tokens) == 2 and tokens[1] == "Bearer renewed"


def test_rate_limit_passes_retry_after(tmp_path):
    reply = httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "slow"}})
    response = post(tmp_path, lambda request: reply)
    assert response.status_code == 429 and response.headers["retry-after"] == "7"
    assert response.json()["error"] == {"type": "rate_limit_error", "message": "slow"}


def test_ordinary_rate_limit_may_retry(tmp_path):
    reply = httpx.Response(429, json={"error": {"code": "rate_limit_exceeded", "message": "slow"}})
    assert "x-should-retry" not in post(tmp_path, lambda request: reply).headers


def test_transient_5xx_is_retried_before_the_stream_starts(tmp_path, monkeypatch):
    monkeypatch.setattr("src.upstream.RETRY_DELAYS", (0.0, 0.0))
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(503, json={"error": {"message": "busy"}}) if len(seen) == 1 \
            else httpx.Response(200, content=OK)

    response = post(tmp_path, handler, {**REQUEST, "stream": True})
    assert response.status_code == 200 and len(seen) == 2


def test_a_short_retry_after_is_waited_out_but_a_long_one_passes_through(tmp_path, monkeypatch):
    monkeypatch.setattr("src.upstream.RETRY_DELAYS", (0.0, 0.0))
    seen = []

    def short(request):
        seen.append(request)
        return httpx.Response(429, headers={"retry-after": "0"}, json={"error": {"message": "slow"}}) \
            if len(seen) == 1 else httpx.Response(200, content=OK)

    assert post(tmp_path, short).status_code == 200 and len(seen) == 2
    long_seen = []

    def long(request):
        long_seen.append(request)
        return httpx.Response(429, headers={"retry-after": "60"}, json={"error": {"message": "slow"}})

    response = post(tmp_path, long)
    assert response.status_code == 429 and len(long_seen) == 1 and response.headers["retry-after"] == "60"


@pytest.mark.parametrize("message,calls,status", [("The encrypted content could not be verified", 2, 200),
                                                  ("bad tool", 1, 400)])
def test_unreadable_reasoning_is_dropped_once(tmp_path, message, calls, status):
    seen = []

    def handler(request):
        seen.append([item["type"] for item in json.loads(request.content)["input"]])
        if len(seen) == 1:
            return httpx.Response(400, json={"error": {"message": message}})
        return httpx.Response(200, content=OK)

    history = [{"role": "assistant", "content": [{"type": "redacted_thinking", "data": "ccb1:gpt-x:AB"},
                                                 {"type": "text", "text": "ok"}]}]
    assert post(tmp_path, handler, {**REQUEST, "messages": history}).status_code == status
    assert len(seen) == calls and seen[-1] == (["message"] if calls == 2 else ["reasoning", "message"])


def test_closing_a_pending_call_cancels_it():
    async def run():
        opening = Opening(asyncio.sleep(60))
        assert not await opening.wait(0.01)
        await opening.close()
        return opening.task.cancelled()

    assert asyncio.run(run())


def test_idle_ticks():
    async def slow():
        await asyncio.sleep(0.05)
        yield 1

    async def run():
        return [item async for item in with_idle_ticks(slow(), 0.01)]

    items = asyncio.run(run())
    assert items[0] is None and items[-1] == 1


def test_sse_split_across_chunks():
    async def chunks():
        for byte in OK:
            yield bytes([byte])

    async def run():
        return [event async for event in sse_events(httpx.Response(200, content=chunks()))]

    assert [event["type"] for event in asyncio.run(run())] == ["response.output_text.delta", "response.completed"]
