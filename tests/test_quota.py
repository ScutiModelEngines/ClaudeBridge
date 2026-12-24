import asyncio
import logging
import time

import httpx
import pytest

from src.app import build_app
from src.errors import upstream_error
from src.quota import quota_note
from tests.bridge_calls import OK, REQUEST, post
from tests.helpers import token, write_auth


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
