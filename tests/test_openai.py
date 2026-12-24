"""The /openai/v1/messages route: the public API with the user's key, against a mock transport."""
import json

import httpx
import pytest

from tests.bridge_calls import OK, REQUEST, post

PATH = "/openai/v1/messages"
SUMMARY = {**REQUEST, "thinking": {"type": "enabled"}, "output_config": {"effort": "max"}}


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setattr("src.openai_api.load_key", lambda provider: "sk-fixture")


def ask(tmp_path, handler, body=REQUEST):
    return post(tmp_path, handler, body, path=PATH)


def test_sends_the_api_key_and_no_codex_headers(tmp_path, key):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=OK)

    assert ask(tmp_path, handler).status_code == 200
    sent = seen[0]
    assert str(sent.url) == "https://api.openai.com/v1/responses"
    assert sent.headers["authorization"] == "Bearer sk-fixture"
    assert not {"originator", "chatgpt-account-id", "openai-beta"} & set(sent.headers)


def test_a_claude_model_takes_the_openai_tier(tmp_path, key):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["model"])
        return httpx.Response(200, content=OK)

    ask(tmp_path, handler, {**REQUEST, "model": "claude-haiku-5-5"})
    assert seen == ["gpt-5.6-terra"]


def test_no_key_is_final_and_calls_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("src.openai_api.load_key", lambda provider: None)
    response = ask(tmp_path, lambda request: pytest.fail("called without a key"))
    assert response.status_code == 401 and response.headers["x-should-retry"] == "false"


def test_the_key_is_not_sent_over_plain_http_to_another_host(tmp_path, key):
    (tmp_path / "routers.json").write_text(json.dumps({"openai": {"url": "http://lan.invalid"}}))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("src.provider_settings.bridge_dir", lambda: tmp_path)
        response = ask(tmp_path, lambda request: pytest.fail("sent over plain HTTP"))
    assert response.status_code == 400


def test_a_refused_key_is_not_quoted(tmp_path, key, caplog):
    error = {"error": {"message": "Incorrect API key provided: sk-fix***ture.", "code": "invalid_api_key"}}
    response = ask(tmp_path, lambda request: httpx.Response(401, json=error))
    assert response.status_code == 401 and "sk-fix" not in response.text + caplog.text


def test_refused_reasoning_options_are_dropped(tmp_path, key):
    sent = []

    def handler(request):
        reasoning = json.loads(request.content)["reasoning"]
        sent.append(reasoning)
        if "summary" in reasoning:
            return httpx.Response(400, json={"error": {"message": "Verify to generate reasoning summaries."}})
        if reasoning["effort"] == "max":
            return httpx.Response(400, json={"error": {"message": "reasoning.effort 'max' is not supported."}})
        return httpx.Response(200, content=OK)

    assert ask(tmp_path, handler, SUMMARY).status_code == 200
    assert sent == [{"effort": "max", "summary": "auto"}, {"effort": "max"}, {"effort": "xhigh"}]
