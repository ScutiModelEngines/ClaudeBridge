import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.ui.events import MapState, map_line
from src.ui.insights import context_summary, failure_class, predicted_percent, relative_edit, summarize_rows
from src.ui.project import project_context
from src.ui.workflow import check_start, import_plan, ownership_report, git_workspace_changes


def test_stream_regression():
    rows = json.loads((Path(__file__).parent / "fixtures/session-stream.json").read_text(encoding="utf-8-sig"))
    state = MapState()
    events = [event for row in rows for event in map_line(row, state)]
    assert sum(event["type"] == "tool_use" for event in events) == 1
    assert any(event["type"] == "permission_request" for event in events)
    assert any(event["type"] == "tool_result" and event["is_error"] for event in events)
    assert any(event["type"] == "usage" for event in events)
    summary = summarize_rows(rows)
    assert summary["tool_calls"] == 1
    assert summary["tool_errors"] == {"timeout": 1}
    assert summary["models"]["fixture-model"]["output_tokens"] == 3
    assert "operation timed out" not in json.dumps(summary)


def test_context_and_paths(tmp_path):
    (tmp_path / "pyproject.toml").touch()
    assert "pyproject.toml" in project_context(str(tmp_path))["markers"]
    context = context_summary({"used": 800, "window": 1000, "percent": 80,
                               "categories": [{"name": "MCP tools", "percent": 15}]})
    assert context["mcp_percent"] == 15
    assert context["categories"] == [{"name": "MCP tools", "percent": 15}]
    assert predicted_percent(context, "x" * 200) == 85
    assert relative_edit(str(tmp_path), "../outside") is None
    assert relative_edit(str(tmp_path), "a.py") == "a.py"
    assert failure_class("rate limit exceeded") == "quota"


def test_import_and_cross_workspace_conflicts(tmp_path):
    def item(name, files, deps=()):
        return {"title": name, "prompt": "implement", "model": "sonnet", "files": files, "depends_on": list(deps)}
    root = str(tmp_path)
    tasks = import_plan([], [item("one", ["src/a.py"]), item("two", ["src/b.py"], ["one"])], root)
    assert tasks[1]["depends_on"] == [tasks[0]["id"]]
    with pytest.raises(ValueError):
        import_plan(tasks, [item("three", ["a"], ["unknown"])], root)
    assert len(tasks) == 2
    other = import_plan([], [item("other", ["a.py"])], str(tmp_path / "src"))[0]
    other["status"] = "running"
    with pytest.raises(ValueError, match="overlapping"):
        check_start([*tasks, other], tasks[0], root)
    report = ownership_report(tasks[0], {"confirmed_edits": ["src/a.py", "wrong.py"]})
    assert report["outside_ownership"] == ["wrong.py"]
    with patch("src.ui.workflow.project_context", return_value={"git_root": root}), patch("src.ui.workflow.subprocess.run") as run:
        run.return_value.stdout = b" M src/a.py\0?? .env\0"
        result = git_workspace_changes(root)
    assert result["files"] == [str(Path("src/a.py"))]
