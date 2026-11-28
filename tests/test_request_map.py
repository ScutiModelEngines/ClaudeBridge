import pytest

from src.errors import BridgeError
from src.request_map import short_name, to_codex

SCHEMA = {"type": "object", "properties": {}}


def build(**extra):
    return to_codex({"model": "gpt-x", "messages": [{"role": "user", "content": "hi"}], **extra})


def test_plain_request():
    payload, _ = to_codex({"model": "gpt-x", "max_tokens": 9, "temperature": 1,
                           "system": [{"type": "text", "text": "a", "cache_control": {}}, {"type": "text", "text": "b"}],
                           "messages": [{"role": "user", "content": "hi"}, {"role": "system", "content": "s"}]}, "sess")
    assert payload["instructions"] == "a\n\nb"
    assert payload["input"] == [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]},
        {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "s"}]}]
    assert payload["store"] is False and payload["stream"] is True and payload["prompt_cache_key"] == "sess"
    assert payload["reasoning"] == {"effort": "medium"}
    assert not {"max_output_tokens", "temperature", "tools", "tool_choice"} & payload.keys()


def test_tool_loop_keeps_order():
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AA"}}
    payload, _ = to_codex({"model": "gpt-x", "messages": [
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "x"}, {"type": "text", "text": "ok"},
                                          {"type": "tool_use", "id": "c1", "name": "Read", "input": {"p": 1}},
                                          {"type": "tool_use", "id": "c2", "name": "Read", "input": {}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": [{"type": "text", "text": "one"}, image]},
            {"type": "tool_result", "tool_use_id": "c2", "content": "bad", "is_error": True},
            {"type": "text", "text": "after"}]}]})
    items = payload["input"]
    assert [i["type"] for i in items] == ["message", "function_call", "function_call",
                                          "function_call_output", "function_call_output", "message"]
    assert items[0]["content"] == [{"type": "output_text", "text": "ok"}]
    assert items[1] == {"type": "function_call", "call_id": "c1", "name": "Read", "arguments": '{"p": 1}'}
    assert [items[3]["output"], items[4]["output"]] == ["one", "Error: bad"]
    assert items[5]["content"] == [{"type": "input_image", "image_url": "data:image/png;base64,AA"},
                                   {"type": "input_text", "text": "after"}]


def test_url_image_and_unsupported_block():
    payload, _ = to_codex({"model": "gpt-x", "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "url", "url": "https://x/i.png"}}, {"type": "document", "source": {}}]}]})
    assert payload["input"][0]["content"] == [{"type": "input_image", "image_url": "https://x/i.png"},
                                              {"type": "input_text", "text": "[unsupported document block omitted]"}]


def test_tools_long_names_and_server_tools():
    long = "mcp__" + "x" * 80
    payload, names = build(tools=[{"name": long, "input_schema": SCHEMA},
                                  {"type": "web_search_20250305", "name": "web_search"}],
                           tool_choice={"type": "tool", "name": long, "disable_parallel_tool_use": True})
    short = short_name(long)
    assert len(short) == 64 and names == {short: long}
    assert payload["tools"] == [{"type": "function", "name": short, "description": "", "parameters": SCHEMA,
                                 "strict": False}]
    assert payload["tool_choice"] == {"type": "function", "name": short} and payload["parallel_tool_calls"] is False


@pytest.mark.parametrize("kind,expected", [("auto", "auto"), ("any", "required"), ("none", "none")])
def test_tool_choice(kind, expected):
    payload, _ = build(tools=[{"name": "t", "input_schema": SCHEMA}], tool_choice={"type": kind})
    assert payload["tool_choice"] == expected


def test_forced_server_tool_is_not_sent():
    payload, _ = build(tools=[{"name": "t", "input_schema": SCHEMA}], tool_choice={"type": "tool", "name": "web_search"})
    assert "tool_choice" not in payload


def test_effort_and_json_schema():
    payload, _ = build(output_config={"effort": "max", "format": {"type": "json_schema", "schema": SCHEMA}})
    assert payload["reasoning"] == {"effort": "high"} and payload["text"]["format"]["schema"] == SCHEMA


@pytest.mark.parametrize("body", [{"model": "claude-opus", "messages": []}, {"model": "gpt-x"}, [],
                                  {"model": "gpt-x", "messages": [{"role": "user"}]}])
def test_bad_requests(body):
    with pytest.raises(BridgeError) as error:
        to_codex(body)
    assert error.value.status == 400
