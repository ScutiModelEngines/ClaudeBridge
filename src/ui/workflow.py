"""Explicitly approved task waves; never choose a model within a router combo."""
from pathlib import Path
import subprocess
from src.ui.project import project_context
from src.ui.request_fields import CHOICES
from uuid import uuid4


def add_task(tasks: list[dict], body: dict, cwd: str) -> dict:
    if len(tasks) >= 100:
        raise ValueError("At most 100 tasks per workflow.")
    title, prompt, model = (body.get(k) for k in ("title", "prompt", "model"))
    if not isinstance(title, str) or not title.strip() or len(title) > 120:
        raise ValueError("Enter a task title, up to 120 characters.")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 20000:
        raise ValueError("Enter a task prompt, up to 20,000 characters.")
    if model not in CHOICES["model"]:
        raise ValueError("Select a task model.")
    # Empty means: use the session's own provider or effort when the task starts.
    provider, effort = (body.get(k) or None for k in ("provider", "effort"))
    if provider is not None and provider not in CHOICES["provider"]:
        raise ValueError("Select a supported provider.")
    if effort is not None and effort not in CHOICES["effort"]:
        raise ValueError("Select a supported effort level.")
    dependencies = body.get("depends_on", [])
    if not isinstance(dependencies, list) or any(not isinstance(d, str) or d not in
            {t["id"] for t in tasks} for d in dependencies):
        raise ValueError("Dependencies must be existing tasks.")
    files = body.get("files", [])
    if not isinstance(files, list) or not files or len(files) > 100:
        raise ValueError("List the files this task owns.")
    root = Path(cwd).resolve()
    paths = []
    for value in files:
        if not isinstance(value, str) or not value.strip() or Path(value).is_absolute():
            raise ValueError("Owned files must be paths relative to the project.")
        path = (root / value).resolve()
        if not path.is_relative_to(root) or path == root:
            raise ValueError("Owned files must stay inside the project.")
        paths.append(str(path.relative_to(root)))
    return {"id": uuid4().hex, "title": title.strip(), "prompt": prompt, "model": model,
            "provider": provider, "effort": effort, "files": list(dict.fromkeys(paths)), "depends_on": list(dict.fromkeys(dependencies)),
            "status": "pending", "session_id": None, "cwd": str(root)}


def check_start(tasks: list[dict], task: dict, cwd: str) -> None:
    if task["status"] != "pending":
        raise ValueError("Only pending tasks can be started.")
    done = {t["id"] for t in tasks if t["status"] == "completed"}
    if not set(task["depends_on"]) <= done:
        raise ValueError("Complete the prerequisite tasks first.")
    root = Path(cwd).resolve()
    paths = [(root / name).resolve() for name in task["files"]]
    for other in tasks:
        if other["status"] not in ("starting", "running"):
            continue
        for name in other["files"]:
            path = (Path(other.get("cwd") or cwd) / name).resolve()
            if any(path == p or path.is_relative_to(p) or p.is_relative_to(path) for p in paths):
                raise ValueError("An active task owns overlapping files.")


def task_prompt(task: dict, cwd: str) -> str:
    return (f"Task: {task['title']}\nProject: {cwd}\n"
            "Read the applicable AGENTS.md. Implement only the requested change.\n"
            "Own only these files: " + ", ".join(task["files"]) + "\n"
            "Do not write or run tests, write README files, commit, create a branch or worktree. "
            "Report changed files and unfinished work to the orchestrator.\n\n" + task["prompt"])


def import_plan(tasks: list[dict], plan: object, cwd: str) -> list[dict]:
    """Import ordered tasks atomically, referencing earlier titles."""
    if not isinstance(plan, list) or not plan or len(plan) + len(tasks) > 100:
        raise ValueError("Import a JSON array of tasks (maximum 100 total).")
    result = list(tasks)
    names = {t["title"]: t["id"] for t in result}
    for item in plan:
        if not isinstance(item, dict):
            raise ValueError("Each plan entry must be an object.")
        title = item.get("title")
        deps = item.get("depends_on", [])
        if not isinstance(title, str) or title.strip() in names or not isinstance(deps, list):
            raise ValueError("Import requires unique titles and dependency arrays.")
        if any(not isinstance(d, str) or d not in names for d in deps):
            raise ValueError("Dependencies must name earlier tasks.")
        task = add_task(result, {**item, "depends_on": [names[d] for d in deps]}, cwd)
        result.append(task)
        names[task["title"]] = task["id"]
    return result


def ownership_report(task: dict, checkpoint: dict) -> dict:
    root = Path(task["cwd"]).resolve()
    owned = [(root / path).resolve() for path in task["files"]]
    edits = checkpoint.get("confirmed_edits", [])
    outside = [name for name in edits if not any((root / name).resolve().is_relative_to(path) for path in owned)]
    return {"confirmed_edits": edits, "outside_ownership": outside,
            "scope": "Successful file-edit tool calls only; shell changes and Git attribution are not verified.",
            "outcome": checkpoint.get("outcome", "unknown")}


def git_workspace_changes(cwd: str) -> dict:
    """Read-only workspace status, not evidence that a particular task made the changes."""
    repo = project_context(cwd).get("git_root")
    if not repo:
        return {"available": False, "reason": "No enclosing repository"}
    try:
        proc = subprocess.run(["git", "--no-optional-locks", "-C", repo, "status",
                               "--porcelain=v1", "-z", "--untracked-files=all", "--", str(Path(cwd).resolve())],
                              capture_output=True, timeout=5, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return {"available": False, "reason": "Git status unavailable"}
    entries = proc.stdout.decode("utf-8", errors="replace").split("\0")
    files = []
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        names = [entry[3:]]
        if any(flag in entry[:2] for flag in "RC") and index < len(entries):
            names.append(entries[index])
            index += 1
        for name in names:
            path = Path(repo) / name
            if path.is_relative_to(Path(cwd).resolve()):
                relative = path.relative_to(Path(cwd).resolve())
                if not any(part.startswith(".env") or part.lower() in ("secrets", ".secrets") for part in relative.parts):
                    files.append(str(relative))
    return {"available": True, "files": list(dict.fromkeys(files))[:300],
            "scope": "Current Git working tree, including changes by other tasks or the user; not task attribution."}
