"""Task plans and project context."""
import pytest


def test_project_context_and_workflow_ownership(tmp_path):
    from src.ui.project import project_context
    from src.ui.workflow import add_task, check_start, task_prompt
    (tmp_path / "AGENTS.md").touch()
    repo = tmp_path / "app"
    repo.mkdir()
    (repo / ".git").mkdir()
    source = repo / "src"
    source.mkdir()
    (repo / "AGENTS.md").touch()
    project = project_context(str(source))
    assert project["git_root"] == str(repo)
    assert project["instructions"][-1] == str(repo / "AGENTS.md")
    first = add_task([], {"title": "One", "prompt": "Update", "model": "sonnet", "files": ["src/a.py"]}, str(repo))
    second = add_task([first], {"title": "Two", "prompt": "Update", "model": "opus",
                                 "files": ["src/a.py"], "depends_on": [first["id"]]}, str(repo))
    with pytest.raises(ValueError, match="prerequisite"):
        check_start([first, second], second, str(repo))
    first["status"] = "completed"
    check_start([first, second], second, str(repo))
    first["status"] = "running"
    second["depends_on"] = []
    with pytest.raises(ValueError, match="overlapping"):
        check_start([first, second], second, str(repo))
    with pytest.raises(ValueError, match="inside"):
        add_task([], {"title": "Escape", "prompt": "No", "model": "sonnet", "files": ["../outside"]}, str(repo))
    assert "Do not write or run tests" in task_prompt(first, str(repo))


def test_workflow_task_provider_and_effort(tmp_path):
    from src.ui.workflow import add_task
    base = {"title": "T", "prompt": "p", "model": "sonnet", "files": ["a.py"]}
    task = add_task([], {**base, "provider": "claude", "effort": "high"}, str(tmp_path))
    assert (task["provider"], task["effort"]) == ("claude", "high")
    task = add_task([], {**base, "provider": "", "effort": ""}, str(tmp_path))
    assert (task["provider"], task["effort"]) == (None, None)
    for bad in ({"provider": "nope"}, {"effort": "huge"}):
        with pytest.raises(ValueError):
            add_task([], {**base, **bad}, str(tmp_path))
