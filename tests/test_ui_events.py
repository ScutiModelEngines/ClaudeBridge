"""What Claude Code writes, as browser events."""
from src.ui.context_report import parse_context
from src.ui.conversations.history_events import history_events
from src.ui.events import MapState, map_line
from tests.ui_fakes import CONTEXT, task_call, task_result


def test_model_breakdown_only_counts_new_tokens():
    state = MapState(last_total_tokens=0)
    def sample(tokens):
        return map_line({"type": "result", "modelUsage": {
            "a": {"inputTokens": tokens, "cacheReadInputTokens": 12},
        }}, state)[0]["model_deltas"]

    assert sample(10) == [{"model": "a", "inputTokens": 10, "cacheReadInputTokens": 12}]
    assert sample(10) == []
    assert sample(13) == [{"model": "a", "inputTokens": 3, "cacheReadInputTokens": 0}]
    assert sample(1) == []


def test_parse_context():
    context = parse_context(CONTEXT)
    assert (context["used"], context["window"], context["percent"]) == (61500, 200000, 31.0)
    assert context["categories"] == [{"name": "System prompt", "tokens": 6100, "percent": 3.0},
                                     {"name": "Messages", "tokens": 17400, "percent": 8.7}]
    assert parse_context("Hi! Howdy!") is None


def test_parse_context_reported_files():
    context = parse_context(CONTEXT + (
        "\n### Memory Files\n\n| Type | Path | Tokens |\n| --- | --- | --- |\n"
        "| Project | `CLAUDE.md` | 1k |\n| AutoMem | memory/MEMORY.md | 20 |\n"
        "| TeamMem | team/MEMORY.md | 10 |\n| Project | `CLAUDE.md` | 1k |\n"
        "| malformed | ignored | unknown |\n"
    ))
    assert context["instructions"] == ["CLAUDE.md"]
    assert context["memory_files"] == ["memory/MEMORY.md", "team/MEMORY.md"]
    assert "memory_files" not in parse_context(CONTEXT)


def test_map_line_tool_call_and_usage():
    state = MapState(turn_started_at=1.0, now=3.0)
    lines = [
        {"type": "stream_event", "event": {"type": "message_start", "message": {"id": "m1"}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                           "delta": {"type": "text_delta", "text": "Hi"}}},
        {"type": "stream_event", "event": {"type": "content_block_start", "index": 1,
                                           "content_block": {"type": "tool_use", "id": "t1", "name": "PowerShell"}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "index": 1,
                                           "delta": {"type": "input_json_delta", "partial_json": '{"command":'}}},
        {"type": "stream_event", "event": {"type": "content_block_delta", "index": 1,
                                           "delta": {"type": "input_json_delta", "partial_json": '"ls"}'}}},
        {"type": "stream_event", "event": {"type": "content_block_stop", "index": 1}},
        {"type": "result", "total_cost_usd": 0.25, "usage": {"input_tokens": 5, "output_tokens": 2}},
    ]
    events = [event for line in lines for event in map_line(line, state)]
    assert [event["type"] for event in events] == ["text_delta", "tool_use", "usage", "status"]
    assert events[1]["input"] == {"command": "ls"}
    assert (events[2]["cost_usd"], events[2]["last_cost_usd"], events[2]["duration_s"]) == (0.25, 0.25, 2.0)


def test_a_turn_counts_the_tokens_of_its_subagents_and_not_those_of_earlier_turns():
    def tokens(state, main, total):
        return map_line({"type": "result", "usage": {"input_tokens": main - 5, "cache_read_input_tokens": 5},
                         "modelUsage": {"a": {"inputTokens": total - 3, "outputTokens": 1},
                                        "b": {"cacheReadInputTokens": 1, "cacheCreationInputTokens": 1}}}, state)[0]["tokens"]

    new = MapState(last_total_tokens=0)
    assert [tokens(new, 10, 30), tokens(new, 10, 40)] == [30, 10]
    resumed = MapState()  # Claude Code brings the total of the earlier turns back
    assert [tokens(resumed, 10, 500), tokens(resumed, 10, 530)] == [10, 30]


def test_task_tools_build_the_task_list_from_confirmed_results():
    state = MapState()

    def todos(line):
        return [event["items"] for event in map_line(line, state) if event["type"] == "todos"]

    assert todos(task_call("a", "TaskCreate", subject="Read")) == []
    assert todos(task_call("b", "TaskCreate", subject="Write")) == []
    read = {"content": "Read", "status": "pending"}
    write = {"content": "Write", "status": "pending"}
    assert todos(task_result("a", task={"id": "7", "subject": "Read"})) == [[read]]
    assert todos(task_result("b", "Task #9 created successfully: Write")) == [[read, write]]
    assert todos(task_call("c", "TaskUpdate", taskId="7", status="completed")) == []
    assert todos(task_result("c", success=False)) == []
    assert state.tasks["7"] == read
    todos(task_call("denied", "TaskCreate", subject="Denied"))
    assert todos(task_result("denied", error=True)) == []
    todos(task_call("d", "TaskUpdate", taskId="7", status="completed"))
    done = {"content": "Read", "status": "completed"}
    assert todos(task_result("d", success=True)) == [[done, write]]
    todos(task_call("e", "TaskUpdate", taskId="9", status="deleted"))
    assert todos(task_result("e", success=True)) == [[done]]


def test_task_list_shows_only_the_current_request_tasks():
    def request(prompt, tool_id, subject, task_id):
        created = task_result(tool_id, task={"id": task_id, "subject": subject})
        created["toolUseResult"] = created.pop("tool_use_result")
        return [{"type": "user", "message": {"content": prompt}},
                task_call(tool_id, "TaskCreate", subject=subject), created]

    first = request("first", "a", "Old", "7")
    second = request("second", "b", "New", "9")
    events = history_events(first + second)
    shown = [event["items"] for event in events if event["type"] == "todos"]
    assert shown == [[{"content": "Old", "status": "pending"}], [],
                     [{"content": "New", "status": "pending"}]]
    state = MapState()
    history_events(first + second, state)
    assert list(state.tasks) == ["9"]


def test_usage_event_tells_when_the_turn_ran_and_on_which_model():
    state = MapState(turn_started_at=100.0, now=0.0)
    map_line({"type": "assistant", "message": {"id": "m", "role": "assistant", "model": "gpt-x",
                                               "content": [{"type": "text", "text": "hi"}]}}, state)
    state.now = 160.0
    usage = map_line({"type": "result", "total_cost_usd": 0.1, "duration_ms": 59000}, state)[0]
    assert (usage["started_at"], usage["finished_at"], usage["model"], usage["duration_s"]) == (100.0, 160.0, "gpt-x", 59.0)


def test_task_titles_lose_a_model_placeholder():
    state = MapState()
    block = {"id": "t1", "name": "TodoWrite", "input": {"todos": [
        {"content": "<value#851b90a7> Read the plan", "status": "pending"}, {"content": "Plain", "status": "pending"}]}}
    events = map_line({"type": "assistant", "message": {"id": "m1", "content": [dict(block, type="tool_use")]}}, state)
    todos = next(event for event in events if event["type"] == "todos")
    assert [item["content"] for item in todos["items"]] == ["Read the plan", "Plain"]


def test_a_finished_turn_leaves_unfinished_checklist_items_open():

    def write(state):
        block = {"type": "tool_use", "id": "t1", "name": "TodoWrite", "input": {"todos": [
            {"content": "Audit", "status": "in_progress"}, {"content": "Report", "status": "pending"}]}}
        return {"type": "assistant", "message": {"id": "m1", "stop_reason": state, "content": [block]}}

    expected = [{"content": "Audit", "status": "in_progress"}, {"content": "Report", "status": "pending"}]
    for subtype in ("success", "error_during_execution"):
        state = MapState()
        assert [event["items"] for event in map_line(write(None), state) if event["type"] == "todos"] == [expected]
        events = map_line({"type": "result", "subtype": subtype}, state)
        assert not any(event["type"] == "todos" for event in events)
    assert [event["items"] for event in history_events([write("end_turn")]) if event["type"] == "todos"] == [expected]
