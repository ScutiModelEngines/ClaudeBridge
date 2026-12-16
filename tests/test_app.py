import asyncio
import base64
import json
import logging
import os
import time

import httpx
import pytest

from src.app import build_app
from src.errors import upstream_error
from src.quota import quota_note
from src.upstream import CODEX_URL, Opening, sse_events, with_idle_ticks
from src.version import fingerprint
from tests.helpers import token, write_auth

REQUEST = {"model": "gpt-x", "messages": [{"role": "user", "content": "hi"}]}


def sse(*events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode()


OK = sse({"type": "response.output_text.delta", "delta": "a b"},
         {"type": "response.completed", "response": {"usage": {"input_tokens": 1, "output_tokens": 1}}})


def post(tmp_path, handler, body=REQUEST, headers=None, path="/v1/messages?beta=true", **options):
    write_auth(tmp_path, token(3600))
    app = build_app(tmp_path, httpx.MockTransport(handler), **options)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            content = body if isinstance(body, bytes) else json.dumps(body).encode()
            return await client.post(path, content=content, headers=headers or {})

    return asyncio.run(run())


def never(request):
    raise AssertionError("upstream must not be called")


def test_stream(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=OK)

    response = post(tmp_path, handler, {**REQUEST, "stream": True}, {"x-claude-code-session-id": "s1"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    names = [line[7:] for line in response.text.split("\n") if line.startswith("event: ")]
    assert names == ["message_start", "content_block_start", "content_block_delta", "content_block_stop",
                     "message_delta", "message_stop"]
    sent = seen[0]
    assert str(sent.url) == CODEX_URL and sent.headers["session-id"] == "s1"
    assert sent.headers["chatgpt-account-id"] == "acc" and sent.headers["originator"] == "claude-bridge"


def test_non_stream(tmp_path):
    response = post(tmp_path, lambda request: httpx.Response(200, content=OK))
    assert response.json()["content"] == [{"type": "text", "text": "a b"}]


def test_non_stream_early_end(tmp_path):
    response = post(tmp_path, lambda request: httpx.Response(200, content=b""))
    assert response.status_code == 502 and response.json()["type"] == "error"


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


def test_plan_limit_stops_retries_and_shows_the_reset(tmp_path):
    reply = httpx.Response(429, json={"error": {"type": "usage_limit_reached", "message": "limit",
                                                "resets_at": int(time.time()) + 7230}})
    response = post(tmp_path, lambda request: reply)
    assert response.status_code == 429 and response.headers["x-should-retry"] == "false"
    message = response.json()["error"]["message"]
    assert message.startswith("limit. The limit resets ") and message.endswith("(in 2 h 0 min).")


@pytest.mark.parametrize("resets_at", [None, "soon", 10 ** 30])
def test_plan_limit_without_a_usable_reset_time(resets_at):
    error = upstream_error(429, "usage_limit_reached", "limit", resets_at=resets_at)
    assert error.final and error.message == "limit"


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


def test_reasoning_comes_back_as_a_block(tmp_path):
    reply = sse({"type": "response.output_item.done", "item": {"type": "reasoning", "encrypted_content": "AB"}},
                {"type": "response.output_item.done", "item": {"type": "function_call", "call_id": "c", "name": "t",
                                                               "arguments": "{}"}},
                {"type": "response.completed", "response": {}})
    body = {**REQUEST, "thinking": {"type": "adaptive"}}
    content = post(tmp_path, lambda request: httpx.Response(200, content=reply), body).json()["content"]
    assert content[0] == {"type": "redacted_thinking", "data": "ccb1:gpt-x:AB"} and content[1]["type"] == "tool_use"
    without = post(tmp_path, lambda request: httpx.Response(200, content=reply)).json()["content"]
    assert [block["type"] for block in without] == ["tool_use"]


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


def test_context_length(tmp_path):
    reply = httpx.Response(400, json={"error": {"code": "context_length_exceeded", "message": "big"}})
    response = post(tmp_path, lambda request: reply)
    assert response.status_code == 400 and response.json()["error"]["message"] == "prompt is too long: big"


@pytest.mark.parametrize("headers", [{"origin": "https://evil.example"}, {"host": "evil.example:29654"}])
def test_foreign_clients_get_403(tmp_path, headers):
    assert post(tmp_path, never, headers=headers).status_code == 403


def test_failures_are_logged_in_one_short_line(tmp_path, caplog):
    reply = httpx.Response(400, json={"error": {"message": "bad\nthing " + "x" * 900}})
    post(tmp_path, lambda request: reply, {**REQUEST, "messages": [{"role": "user", "content": "secret words"}]})
    [line] = [record.getMessage() for record in caplog.records if record.name == "uvicorn.error"]
    assert line.startswith("400 bad thing x") and len(line) == 304 and "secret" not in line


def test_stream_failure_is_logged(tmp_path, caplog):
    failed = sse({"type": "response.failed", "response": {"error": {"message": "boom"}}})
    response = post(tmp_path, lambda request: httpx.Response(200, content=failed), {**REQUEST, "stream": True})
    assert "event: error" in response.text
    assert [r.getMessage() for r in caplog.records if r.name == "uvicorn.error"] == ["502 boom"]


@pytest.mark.parametrize("reply,last", [
    (httpx.Response(200, content=OK), "message_stop"),
    (httpx.Response(429, json={"error": {"message": "slow"}}), "error")])
def test_slow_start_sends_pings(tmp_path, reply, last):
    async def handler(request):
        await asyncio.sleep(0.05)
        return reply

    response = post(tmp_path, handler, {**REQUEST, "stream": True}, ping_interval=0.01)
    names = [line[7:] for line in response.text.split("\n") if line.startswith("event: ")]
    assert response.status_code == 200 and names[:2] == ["message_start", "ping"] and names[-1] == last


def test_quick_stream_failure_keeps_its_status(tmp_path):
    reply = httpx.Response(429, json={"error": {"message": "slow"}})
    assert post(tmp_path, lambda request: reply, {**REQUEST, "stream": True}).status_code == 429


def test_closing_a_pending_call_cancels_it():
    async def run():
        opening = Opening(asyncio.sleep(60))
        assert not await opening.wait(0.01)
        await opening.close()
        return opening.task.cancelled()

    assert asyncio.run(run())


def test_health_reports_changed_code(tmp_path, monkeypatch):
    versions = iter(["old", "old", "new"])
    monkeypatch.setattr("src.app.fingerprint", lambda: next(versions))
    app = build_app(tmp_path)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            return [(await client.get("/health")).text for _ in range(2)]

    assert asyncio.run(run()) == [f'{{"status":"ok","pid":{os.getpid()},"stale":{stale},"login":false}}'
                                  for stale in ("false", "true")]


def test_fingerprint_follows_file_contents(tmp_path):
    (tmp_path / "a.py").write_text("1", encoding="utf-8")
    first = fingerprint(tmp_path)
    assert fingerprint(tmp_path) == first
    (tmp_path / "a.py").write_text("2", encoding="utf-8")
    assert fingerprint(tmp_path) != first


@pytest.mark.parametrize("body", [b"{", {**REQUEST, "model": "other-model"}])
def test_bad_requests(tmp_path, body):
    assert post(tmp_path, never, body).status_code == 400


def test_unknown_path(tmp_path):
    assert post(tmp_path, never, path="/v1/messages/unknown").status_code == 404


def test_count_tokens_is_a_local_estimate(tmp_path):
    body = {**REQUEST, "messages": [{"role": "user", "content": [
        {"type": "text", "text": "hello world"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}}]}]}
    response = post(tmp_path, never, body, path="/v1/messages/count_tokens")
    assert response.status_code == 200 and response.json()["input_tokens"] >= 1000
    assert post(tmp_path, never, body, path="/openai/v1/messages/count_tokens").status_code == 200
    assert post(tmp_path, never, {"model": "claude-sonnet-5-5", "messages": [{"role": "user", "content": "hi"}]},
                path="/v1/messages/count_tokens").status_code == 200
    assert post(tmp_path, never, {**REQUEST, "model": "other-model"},
                path="/v1/messages/count_tokens").status_code == 400


def test_pdf_url_is_downloaded_and_inlined(tmp_path):
    pdf = b"%PDF-1.4 test document"
    sent = []

    def handler(request):
        if request.method == "GET":
            assert str(request.url) == "https://example.com/a.pdf"
            return httpx.Response(200, content=pdf)
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=OK)

    body = {**REQUEST, "messages": [{"role": "user", "content": [
        {"type": "document", "source": {"type": "url", "url": "https://example.com/a.pdf",
                                        "media_type": "application/pdf"}}]}]}
    assert post(tmp_path, handler, body).status_code == 200
    part = sent[0]["input"][0]["content"][0]
    assert part["type"] == "input_file" and part["filename"] == "document.pdf"
    assert part["file_data"].startswith("data:application/pdf;base64,")
    assert base64.b64decode(part["file_data"].split(",", 1)[1]) == pdf


def test_pdf_url_that_is_not_a_pdf_is_refused(tmp_path):
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200, content=b"<html>not a pdf</html>")

    body = {**REQUEST, "messages": [{"role": "user", "content": [
        {"type": "document", "source": {"type": "url", "url": "https://example.com/a.pdf"}}]}]}
    response = post(tmp_path, handler, body)
    assert response.status_code == 400 and "not return a PDF" in response.json()["error"]["message"]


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


def test_events_without_output_still_send_pings(tmp_path):
    async def chunks():
        for _ in range(20):
            await asyncio.sleep(0.005)
            yield sse({"type": "response.in_progress"})
        yield OK

    response = post(tmp_path, lambda request: httpx.Response(200, content=chunks()), {**REQUEST, "stream": True},
                    ping_interval=0.03)
    names = [line[7:] for line in response.text.split("\n") if line.startswith("event: ")]
    assert "ping" in names and names[-1] == "message_stop"


@pytest.mark.parametrize("stream", [True, False])
def test_answers_are_logged_with_tokens_and_plan_use(tmp_path, caplog, stream):
    headers = {"x-codex-primary-used-percent": "2", "x-codex-primary-window-minutes": "300",
               "x-codex-secondary-used-percent": "33.5", "x-codex-secondary-window-minutes": "10080",
               "x-codex-turn-state": "private"}
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    post(tmp_path, lambda request: httpx.Response(200, headers=headers, content=OK), {**REQUEST, "stream": stream})
    assert [r.getMessage() for r in caplog.records if r.name == "uvicorn.error"] == [
        "gpt-x in 1 (cached 0) out 1 | 5 h limit 2% used, 7 d limit 33.5% used"]


@pytest.mark.parametrize("headers", [{}, {"x-codex-primary-used-percent": "secret",
                                          "x-codex-primary-window-minutes": "300"},
                                     {"x-codex-primary-used-percent": "1", "x-codex-primary-window-minutes": "0"}])
def test_unusable_quota_headers_give_no_note(headers):
    assert quota_note(headers) == ""


@pytest.mark.parametrize("status", [200, 429])
def test_quota_serves_the_latest_plan_numbers(tmp_path, status):
    headers = {"x-codex-primary-used-percent": "3", "x-codex-primary-window-minutes": "300",
               "x-codex-primary-reset-at": "1795853110", "x-codex-secondary-used-percent": "nan",
               "x-codex-secondary-window-minutes": "10080", "x-codex-turn-state": "private"}
    write_auth(tmp_path, token(3600))
    replies = iter([httpx.Response(status, headers=headers, content=OK), httpx.Response(400, content=b"")])
    app = build_app(tmp_path, httpx.MockTransport(lambda request: next(replies)))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            before = (await client.get("/quota")).json()
            for _ in range(2):  # the second reply carries no numbers: the earlier ones stay
                await client.post("/v1/messages", json=REQUEST)
            foreign = await client.get("/quota", headers={"origin": "https://evil.example"})
            return before, (await client.get("/quota")).json(), foreign.status_code

    before, after, foreign = asyncio.run(run())
    assert before == {"windows": []} and foreign == 403
    assert after == {"windows": [{"used_percent": 3.0, "window_minutes": 300, "resets_at": 1795853110}]}


def test_fingerprint_covers_subpackages_and_the_provider_table(tmp_path):
    source = tmp_path / "src"
    (source / "ui").mkdir(parents=True)
    seen = {fingerprint(source)}
    (source / "ui" / "page.py").write_text("x = 1")
    seen.add(fingerprint(source))
    (tmp_path / "providers.json").write_text("{}")
    seen.add(fingerprint(source))
    assert len(seen) == 3
