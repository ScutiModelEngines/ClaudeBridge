from src.ui.events import MapState, map_line


def _line(state: MapState, now: float, event: dict) -> list[dict]:
    state.now = now
    return map_line({"type": "stream_event", "event": event}, state)


def _response(state: MapState, start: float, model: str, tokens: int, span: float) -> list[dict]:
    _line(state, start, {"type": "message_start", "message": {"id": f"m{start}", "model": model,
                                                               "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000}}})
    _line(state, start + 1, {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "a"}})
    _line(state, start + 1 + span, {"type": "message_delta", "usage": {"output_tokens": tokens, "cache_read_input_tokens": 1000}})
    return _line(state, start + 1 + span, {"type": "message_stop"})


def test_each_response_and_the_turn_report_tokens_per_second():
    state = MapState(turn_started_at=0.0)
    assert _response(state, 0, "gpt-a", 100, 2) == [{"type": "speed", "model": "gpt-a", "tokens_per_s": 50.0}]
    assert _response(state, 10, "gpt-a", 300, 2) == [{"type": "speed", "model": "gpt-a", "tokens_per_s": 150.0}]
    assert _response(state, 20, "gpt-b", 40, 0.1) == []  # whole parts and few tokens: nothing to say
    assert _response(state, 30, "<synthetic>", 50, 2) == []
    state.now = 40
    usage = map_line({"type": "result", "total_cost_usd": 0, "usage": {}}, state)[0]
    assert usage["speeds"] == [{"model": "gpt-a", "tokens_per_s": 100.0, "min": 50.0, "max": 150.0,
                                "input_tokens": 2020, "output_tokens": 400},
                               {"model": "gpt-b", "tokens_per_s": None, "input_tokens": 1010, "output_tokens": 40}]
    state.turn_started_at = 50.0
    state.now = 60
    assert map_line({"type": "result", "total_cost_usd": 0, "usage": {}}, state)[0]["speeds"] == []


def test_the_model_shows_at_once_and_unmeasured_answers_get_an_estimate():
    state = MapState(turn_started_at=0.0)
    begin = {"type": "message_start", "message": {"id": "m", "model": "claude-a"}}
    assert _line(state, 1, begin) == [{"type": "speed", "model": "claude-a", "tokens_per_s": None}]

    def part(now, text):
        events = _line(state, now, {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}})
        return [(event["tokens_per_s"], event["estimated"]) for event in events if event["type"] == "speed"]

    # Hidden thinking from second 1 to 4 does not slow the running estimate.
    _line(state, 1, {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}})
    assert part(4, "first") == [] and part(4.5, "x" * 100) == [] and part(5, "x" * 100) == [(50.0, True)]
    _line(state, 5, {"type": "message_delta", "usage": {"output_tokens": 400}})
    assert _line(state, 5, {"type": "message_stop"}) == [{"type": "speed", "model": "claude-a", "tokens_per_s": 100.0}]

    # A short stream is estimated from its text, an answer in one part from the wait for it.
    _line(state, 6, begin)
    assert part(6, "Hi") == [] and part(6.2, "x" * 40) == []
    assert _line(state, 6.2, {"type": "message_stop"}) == [
        {"type": "speed", "model": "claude-a", "tokens_per_s": 50.0, "estimated": True}]
    assert map_line({"type": "result", "usage": {}}, state)[0]["speeds"] == [
        {"model": "claude-a", "tokens_per_s": 100.0, "output_tokens": 400}]
    state.turn_started_at = 10.0
    _line(state, 12, {"type": "message_start", "message": {"id": "n", "model": "whole"}})
    _line(state, 12, {"type": "message_delta", "usage": {"output_tokens": 60}})
    _line(state, 12, {"type": "message_stop"})
    assert map_line({"type": "result", "usage": {}}, state)[0]["speeds"] == [
        {"model": "whole", "tokens_per_s": 30.0, "estimated": True, "output_tokens": 60}]
