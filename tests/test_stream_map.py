import pytest

from src.errors import BridgeError
from src.stream_map import StreamTranslator

DELTA = {"type": "response.output_text.delta", "delta": "Hi"}
MESSAGE_DONE = {"type": "response.output_item.done",
                "item": {"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}}


def call(call_id, name="short", arguments='{"a":1}'):
    return {"type": "response.output_item.done",
            "item": {"type": "function_call", "call_id": call_id, "name": name, "arguments": arguments}}


def completed(**response):
    return {"type": "response.completed", "response": response}


def run(*events, names=None):
    translator = StreamTranslator("gpt-x", names or {})
    out = translator.start()
    for event in events:
        out += translator.feed(event)
    return translator, out + translator.end()


def test_text_only_with_usage():
    usage = {"input_tokens": 10, "output_tokens": 3, "input_tokens_details": {"cached_tokens": 4}}
    translator, out = run({"type": "response.created"}, DELTA, DELTA, MESSAGE_DONE, completed(usage=usage))
    assert [name for name, _ in out] == ["message_start", "content_block_start", "content_block_delta",
                                         "content_block_delta", "content_block_stop", "message_delta", "message_stop"]
    message = translator.result()
    assert message["content"] == [{"type": "text", "text": "HiHi"}] and message["stop_reason"] == "end_turn"
    assert message["usage"] == {"input_tokens": 6, "output_tokens": 3, "cache_read_input_tokens": 4,
                                "cache_creation_input_tokens": 0}


def test_text_then_two_tool_calls():
    translator, out = run(DELTA, MESSAGE_DONE, call("c1"), call("c2", "other", "oops"), completed(),
                          names={"short": "original"})
    message = translator.result()
    assert message["stop_reason"] == "tool_use"
    assert message["content"][1] == {"type": "tool_use", "id": "c1", "name": "original", "input": {"a": 1}}
    assert message["content"][2]["input"] == {"_raw": "oops"}
    starts = [data for name, data in out if name == "content_block_start"]
    assert [data["index"] for data in starts] == [0, 1, 2]
    assert starts[1]["content_block"]["input"] == {}
    assert [data["delta"]["partial_json"] for name, data in out
            if name == "content_block_delta" and data["delta"]["type"] == "input_json_delta"] == ['{"a":1}', "oops"]


def test_message_without_deltas():
    translator, _ = run(MESSAGE_DONE, completed())
    assert translator.result()["content"] == [{"type": "text", "text": "Hi"}]


@pytest.mark.parametrize("reason,stop", [("max_output_tokens", "max_tokens"), ("content_filter", "refusal"),
                                         ("interrupted", "end_turn")])
def test_incomplete(reason, stop):
    translator, _ = run(DELTA, {"type": "response.incomplete", "response": {"incomplete_details": {"reason": reason}}})
    assert translator.result()["stop_reason"] == stop


@pytest.mark.parametrize("event,status,text", [
    ({"type": "response.failed", "response": {"error": {"code": "context_length_exceeded", "message": "big"}}}, 400,
     "prompt is too long: big"),
    ({"type": "error", "error": {"code": "rate_limit_exceeded", "message": "slow"}}, 429, "slow"),
    (DELTA, 502, "The model stream ended early.")])
def test_failures(event, status, text):
    translator, out = run(event)
    assert out[-1][0] == "error" and out[-1][1]["error"]["message"] == text
    with pytest.raises(BridgeError) as error:
        translator.result()
    assert error.value.status == status


def added(item_id, call_id, name="short"):
    return {"type": "response.output_item.added",
            "item": {"type": "function_call", "id": item_id, "call_id": call_id, "name": name, "arguments": ""}}


def argument(item_id, delta):
    return {"type": "response.function_call_arguments.delta", "item_id": item_id, "delta": delta}


def finished(item_id, call_id, arguments):
    done = call(call_id, arguments=arguments)
    done["item"]["id"] = item_id
    return done


def sent_arguments(out):
    return [data["delta"]["partial_json"] for name, data in out
            if name == "content_block_delta" and data["delta"]["type"] == "input_json_delta"]


def test_arguments_stream_while_they_grow():
    translator = StreamTranslator("gpt-x", {"short": "original"})
    assert [name for name, _ in translator.feed(added("i1", "c1"))] == ["content_block_start"]
    first = translator.feed(argument("i1", '{"a":'))
    assert sent_arguments(first) == ['{"a":'] and translator.feed(argument("other", "x")) == []
    out = translator.feed(finished("i1", "c1", '{"a":1}')) + translator.feed(completed())
    assert sent_arguments(out) == ["1}"]  # only the part the deltas had not delivered
    assert [name for name, _ in out][:2] == ["content_block_delta", "content_block_stop"]
    message = translator.result()
    assert message["content"] == [{"type": "tool_use", "id": "c1", "name": "original", "input": {"a": 1}}]
    assert message["stop_reason"] == "tool_use"


def test_text_then_two_streamed_calls():
    translator, out = run(DELTA, added("i1", "c1"), argument("i1", "{}"), finished("i1", "c1", "{}"),
                          added("i2", "c2"), finished("i2", "c2", '{"b":2}'), completed())
    assert [data["index"] for name, data in out if name == "content_block_start"] == [0, 1, 2]
    assert [data["index"] for name, data in out if name == "content_block_stop"] == [0, 1, 2]
    assert [block.get("input") for block in translator.result()["content"][1:]] == [{}, {"b": 2}]


def summary(part, delta):
    return {"type": "response.reasoning_summary_text.delta", "summary_index": part, "delta": delta}


def test_reasoning_summary_becomes_a_thinking_block():
    reasoning = {"type": "response.output_item.done", "item": {"type": "reasoning", "encrypted_content": "AB"}}
    translator = StreamTranslator("gpt-x", {}, replay=True)
    out = []
    for event in (summary(0, "Plan"), summary(0, " it"), summary(1, "Check"), reasoning, DELTA, MESSAGE_DONE,
                  completed()):
        out += translator.feed(event)
    content = translator.result()["content"]
    assert [block["type"] for block in content] == ["thinking", "redacted_thinking", "text"]
    assert content[0]["thinking"] == "Plan it\n\nCheck"
    assert [data["index"] for name, data in out if name == "content_block_start"] == [0, 1, 2]
    assert [data["index"] for name, data in out if name == "content_block_stop"] == [0, 1, 2]
    assert "".join(data["delta"]["thinking"] for name, data in out
                   if name == "content_block_delta" and data["delta"]["type"] == "thinking_delta") == "Plan it\n\nCheck"


@pytest.mark.parametrize("after", [(DELTA, MESSAGE_DONE), (added("i1", "c1"), finished("i1", "c1", "{}")), ()])
def test_open_thinking_block_is_closed_by_what_follows(after):
    translator, out = run(summary(0, "Plan"), *after, completed())
    # The signature matters: Claude Code drops a signed block when another model takes over, an unsigned one stays.
    assert translator.result()["content"][0] == {"type": "thinking", "thinking": "Plan", "signature": "ccb1-summary"}
    assert [data["delta"]["signature"] for name, data in out
            if name == "content_block_delta" and data["delta"]["type"] == "signature_delta"] == ["ccb1-summary"]
    starts = [data["index"] for name, data in out if name == "content_block_start"]
    assert [data["index"] for name, data in out if name == "content_block_stop"] == starts


def test_answer_cut_inside_a_call():
    cut = {"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"}}}
    translator, out = run(added("i1", "c1"), argument("i1", '{"a":'), cut)
    assert [name for name, _ in out][-3:] == ["content_block_stop", "message_delta", "message_stop"]
    message = translator.result()
    assert message["content"][0]["input"] == {"_raw": '{"a":'} and message["stop_reason"] == "max_tokens"
