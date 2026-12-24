import pytest

from src.errors import BridgeError
from src.message_items import short_name
from src.reasoning import wrap
from src.request_map import PARALLEL_TOOL_HINT, to_codex
from src.tiers import load_tiers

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


def test_a_call_that_keeps_failing_gets_a_stop_note():
    def turns(count, last_ok=False):
        messages = []
        for n in range(count):
            messages += [{"role": "assistant", "content": [{"type": "tool_use", "id": f"c{n}", "name": "Bash", "input": {"c": "ls x"}}]},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"c{n}", "content": "no such file",
                                                      "is_error": not (last_ok and n == count - 1)}]}]
        return [i for i in to_codex({"model": "gpt-x", "messages": messages})[0]["input"] if i["type"] == "function_call_output"]

    assert "[claude-bridge]" not in turns(2)[-1]["output"]
    assert "failed 3 times" in turns(3)[-1]["output"] and "[claude-bridge]" not in turns(3)[0]["output"]
    assert "[claude-bridge]" not in turns(4, last_ok=True)[-1]["output"]


def test_reasoning_goes_back_in_order_to_its_own_model():
    def history(*assistant):
        return to_codex({"model": "gpt-x", "messages": [{"role": "assistant", "content": list(assistant)}]})[0]["input"]

    own, call = wrap("gpt-x", "AB:C"), {"type": "tool_use", "id": "c1", "name": "Read", "input": {}}
    items = history({"type": "text", "text": "ok"}, own, call)
    assert [i["type"] for i in items] == ["message", "reasoning", "function_call"]
    assert items[1] == {"type": "reasoning", "summary": [], "encrypted_content": "AB:C"}
    foreign = [wrap("gpt-y", "AB"), {"type": "redacted_thinking", "data": "claude"}, {"type": "thinking"}]
    assert [i["type"] for i in history(*foreign, call)] == ["function_call"]
    assert [i["type"] for i in history(call, own)] == ["function_call"]  # nothing follows the reasoning


def test_reasoning_split_over_two_messages_is_kept():
    call = {"type": "tool_use", "id": "c1", "name": "Read", "input": {}}
    payload, _ = to_codex({"model": "gpt-x", "messages": [{"role": "assistant", "content": [wrap("gpt-x", "AB")]},
                                                          {"role": "assistant", "content": [call]}]})
    assert [i["type"] for i in payload["input"]] == ["reasoning", "function_call"]


@pytest.mark.parametrize("extra,asked", [
    ({"thinking": {"type": "adaptive"}}, True), ({"thinking": {"type": "enabled"}}, True),
    ({"thinking": {"type": "disabled"}}, False), ({}, False),
    ({"thinking": {"type": "adaptive"}, "tools": [{"type": "web_search_20250305", "name": "web_search"}]}, False)])
def test_reasoning_is_asked_for_only_with_thinking(extra, asked):
    assert (build(**extra)[0].get("include") == ["reasoning.encrypted_content"]) is asked


@pytest.mark.parametrize("extra,asked", [
    ({"thinking": {"type": "adaptive"}}, True), ({"thinking": {"type": "adaptive", "display": "summarized"}}, True),
    ({"thinking": {"type": "adaptive", "display": "omitted"}}, False),
    ({"thinking": {"type": "disabled"}}, False), ({}, False),
    ({"thinking": {"type": "adaptive"}, "tools": [{"type": "web_search_20250305", "name": "web_search"}]}, True)])
def test_summary_is_asked_for_when_thinking_is_shown(extra, asked):
    assert (build(**extra)[0]["reasoning"].get("summary") == "auto") is asked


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
                                 "strict": False}, {"type": "web_search", "external_web_access": True}]
    assert payload["tool_choice"] == {"type": "function", "name": short} and payload["parallel_tool_calls"] is False


@pytest.mark.parametrize("kind,expected", [("auto", "auto"), ("any", "required"), ("none", "none")])
def test_tool_choice(kind, expected):
    payload, _ = build(tools=[{"name": "t", "input_schema": SCHEMA}], tool_choice={"type": kind})
    assert payload["tool_choice"] == expected


@pytest.mark.parametrize("disable_parallel", [False, True])
def test_independent_tool_calls_and_results_keep_their_batch(disable_parallel):
    calls = [{"type": "tool_use", "id": call_id, "name": "Read", "input": {"path": call_id}} for call_id in ("a", "b")]
    results = [{"type": "tool_result", "tool_use_id": call_id, "content": call_id} for call_id in ("a", "b")]
    payload, _ = to_codex({"model": "gpt-x", "messages": [{"role": "assistant", "content": calls},
                          {"role": "user", "content": results}], "tools": [{"name": "Read", "input_schema": SCHEMA}],
                         "tool_choice": {"type": "auto", "disable_parallel_tool_use": disable_parallel}})

    assert payload["parallel_tool_calls"] is not disable_parallel
    assert (PARALLEL_TOOL_HINT in payload["instructions"]) is not disable_parallel
    assert [(item["type"], item["call_id"]) for item in payload["input"]] == [
        ("function_call", "a"), ("function_call", "b"), ("function_call_output", "a"), ("function_call_output", "b")]


def test_forced_server_tool_is_not_sent():
    payload, _ = build(tools=[{"name": "t", "input_schema": SCHEMA}], tool_choice={"type": "tool", "name": "web_search"})
    assert "tool_choice" not in payload


def test_web_search_only_request():
    tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": 8, "allowed_domains": ["example.com"]}
    payload, names = build(tools=[tool, {"type": "code_execution_20250825", "name": "code_execution"}],
                           tool_choice={"type": "tool", "name": "web_search"})
    assert payload["tools"] == [{"type": "web_search", "external_web_access": True,
                                 "filters": {"allowed_domains": ["example.com"]}}]
    assert payload["tool_choice"] == "required" and names == {}


def test_blocked_domains_are_refused():
    with pytest.raises(BridgeError, match="blocked_domains"):
        build(tools=[{"type": "web_search_20250305", "name": "web_search", "blocked_domains": ["example.com"]}])


@pytest.mark.parametrize("effort,expected", [("low", "low"), ("xhigh", "xhigh"), ("max", "max"), ("other", "medium")])
def test_effort(effort, expected):
    assert build(output_config={"effort": effort})[0]["reasoning"] == {"effort": expected}


@pytest.mark.parametrize("model,thinking,tiers,expected", [
    ("gpt-h", False, {"haiku": "gpt-h", "sonnet": "gpt-s"}, "low"),  # background call
    ("gpt-h", True, {"haiku": "gpt-h", "sonnet": "gpt-s"}, "high"),  # haiku as the session model
    ("gpt-s", False, {"haiku": "gpt-h", "sonnet": "gpt-s"}, "high"),
    ("gpt-s", False, {"haiku": "gpt-s", "sonnet": "gpt-s"}, "high")])  # shared model: leave it alone
def test_haiku_background_calls_use_low_effort(model, thinking, tiers, expected):
    body = {"model": model, "messages": [], "output_config": {"effort": "high"}}
    if thinking:
        body["thinking"] = {"type": "adaptive"}
    assert to_codex(body, tiers=tiers)[0]["reasoning"]["effort"] == expected


def test_json_schema():
    payload, _ = build(output_config={"format": {"type": "json_schema", "schema": SCHEMA}})
    assert payload["text"]["format"]["schema"] == SCHEMA


@pytest.mark.parametrize("model,expected", [("claude-sonnet-5-5", "gpt-s"), ("claude-3-5-haiku-20241022", "gpt-h"),
                                            ("claude-opus-5-5[1m]", "gpt-o"), ("gpt-own", "gpt-own")])
def test_claude_ids_take_the_tier_model(model, expected):
    tiers = {"opus": "gpt-o", "sonnet": "gpt-s", "haiku": "gpt-h"}
    assert to_codex({"model": model, "messages": []}, tiers=tiers)[0]["model"] == expected


@pytest.mark.parametrize("model", ["claude-unknown-9", "llama-opus"])
def test_unknown_models_are_refused(model):
    with pytest.raises(BridgeError, match="setup.bat models"):
        to_codex({"model": model, "messages": []}, tiers={"opus": "gpt-o"})


def test_tier_files(tmp_path):
    (tmp_path / "models.default.json").write_text('{"opus": "gpt-a", "sonnet": "gpt-b"}', encoding="utf-8")
    assert load_tiers(tmp_path) == {"opus": "gpt-a", "sonnet": "gpt-b"}
    (tmp_path / "models.json").write_text('{"opus": "gpt-c", "sonnet": "claude-x"}', encoding="utf-8-sig")
    assert load_tiers(tmp_path) == {"opus": "gpt-c", "sonnet": "gpt-b"}
    (tmp_path / "models.json").write_text("[1", encoding="utf-8")
    assert load_tiers(tmp_path) == {"opus": "gpt-a", "sonnet": "gpt-b"}
    assert set(load_tiers()) >= {"opus", "sonnet", "haiku", "fable"}


@pytest.mark.parametrize("body", [{"model": "claude-opus", "messages": []}, {"model": "gpt-x"}, [],
                                  {"model": "gpt-x", "messages": [{"role": "user"}]}])
def test_bad_requests(body):
    with pytest.raises(BridgeError) as error:
        to_codex(body)
    assert error.value.status == 400


def test_pdf_and_text_documents():
    pdf = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "AA"}}
    plain = {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": "notes"}}
    payload, _ = to_codex({"model": "gpt-x", "messages": [
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "c1", "content": [{"type": "text", "text": "PDF read"}, pdf]},
            {**pdf, "title": "a.pdf"}, plain]}]})
    result, message = payload["input"]
    assert result["output"] == "PDF read"
    data = "data:application/pdf;base64,AA"
    assert message["content"] == [{"type": "input_file", "filename": "document.pdf", "file_data": data},
                                  {"type": "input_file", "filename": "a.pdf", "file_data": data},
                                  {"type": "input_text", "text": "notes"}]
