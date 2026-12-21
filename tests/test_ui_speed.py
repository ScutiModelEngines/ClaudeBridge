from src.ui.events import MapState, map_line


def _line(state: MapState, now: float, event: dict) -> list[dict]:
    state.now = now
    return map_line({"type": "stream_event", "event": event}, state)


def _response(state: MapState, start: float, model: str, tokens: int, span: float) -> list[dict]:
    _line(state, start, {"type": "message_start", "message": {"id": f"m{start}", "model": model}})
    _line(state, start + 1, {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "a"}})
    _line(state, start + 1 + span, {"type": "message_delta", "usage": {"output_tokens": tokens}})
    return _line(state, start + 1 + span, {"type": "message_stop"})


def test_each_response_and_the_turn_report_tokens_per_second():
    state = MapState(turn_started_at=0.0)
    assert _response(state, 0, "gpt-a", 100, 2) == [{"type": "speed", "model": "gpt-a", "tokens_per_s": 50.0}]
    assert _response(state, 10, "gpt-a", 300, 2) == [{"type": "speed", "model": "gpt-a", "tokens_per_s": 150.0}]
    assert _response(state, 20, "gpt-b", 50, 0.1) == []  # too short to time honestly
    assert _response(state, 30, "<synthetic>", 50, 2) == []
    state.now = 40
    usage = map_line({"type": "result", "total_cost_usd": 0, "usage": {}}, state)[0]
    assert usage["speeds"] == [{"model": "gpt-a", "tokens_per_s": 100.0}]
    state.turn_started_at = 50.0
    state.now = 60
    assert map_line({"type": "result", "total_cost_usd": 0, "usage": {}}, state)[0]["speeds"] == []
