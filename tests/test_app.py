import asyncio
import base64
import json

import httpx
import pytest

from src.upstream import CODEX_URL
from tests.bridge_calls import OK, REQUEST, never, post, sse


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
