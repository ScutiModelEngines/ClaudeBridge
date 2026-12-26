"""Changes the task plan of a conversation, and runs its tasks as sessions."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from src.ui.providers.provider_ids import PLAIN_MODELS
from src.ui.providers.provider_models import is_plain
from src.ui.request_fields import text_field
from src.ui.sandbox.place import is_sandbox
from src.ui.workflow import add_task, check_start, git_workspace_changes, import_plan, ownership_report, task_prompt

if TYPE_CHECKING:
    from src.ui.sessions.session import Session
    from src.ui.sessions.session_manager import SessionManager
    from src.ui.store import Store

CheckModel = Callable[[str, str], Awaitable[None]]
_ENDED = ("idle", "stopped", "error")


class WorkflowRunner:
    """The caller holds the workflow lock. A ValueError says why a change is refused."""

    def __init__(self, manager: SessionManager, store: Store) -> None:
        self._manager = manager
        self._store = store

    async def owner_of(self, parent) -> str:
        # Preserve existing plans keyed by web tab ID; new plans follow the Claude conversation.
        if await self._store.workflow(parent.id):
            return parent.id
        conversation = getattr(parent, "claude_session_id", None)
        return "terminal-" + conversation if conversation else parent.id

    async def tasks_of(self, parent) -> list[dict]:
        return await self._store.workflow(await self.owner_of(parent))

    async def change(self, parent, body: dict, check_model: CheckModel) -> list[dict] | dict:
        """Applies one action; returns the new plan, or the answer of an action that only looks at a task."""
        owner_id = await self.owner_of(parent)
        tasks = await self._store.workflow(owner_id)
        action = body.get("action")
        if is_sandbox(parent.cwd) and action in ("add", "import", "start"):
            raise ValueError("Tasks do not work over an SSH connection yet.")
        if action == "add":
            tasks.append(add_task(tasks, body, parent.cwd))
        elif action == "import":
            tasks = import_plan(tasks, body.get("plan"), parent.cwd)
        else:
            task = next((t for t in tasks if t["id"] == body.get("task_id")), None)
            if task is None:
                raise ValueError("Task not found.")
            child = self._child(task)
            if action == "permissions":
                return self._permissions(child)
            if action == "permission":
                return await self._answer(child, body)
            if action == "inspect":
                return self._inspect(task, child, parent.cwd)
            if action == "start":
                await self._start(owner_id, tasks, task, parent, check_model)
            elif action == "stop":
                await self._manager.turns.stop(self._open(child).id)
            elif action == "complete":
                await self._complete(task, child, parent.cwd, body.get("review", ""))
            elif action == "reset":
                self._reset(task, child)
            else:
                raise ValueError("Unsupported workflow action.")
        await self._store.save_workflow(owner_id, tasks)
        return tasks

    async def interrupt_tasks_of(self, session: Session) -> None:
        """The session closes: its unfinished tasks keep what it did."""
        for owner, tasks in (await self._store.workflows()).items():
            changed = False
            for task in tasks:
                if task.get("session_id") == session.id and task.get("status") in ("starting", "running", "interrupted"):
                    task.setdefault("cwd", session.cwd)
                    task["result"] = ownership_report(task, session.checkpoint)
                    task["status"] = "interrupted"
                    changed = True
            if changed:
                await self._store.save_workflow(owner, tasks)

    def _child(self, task: dict) -> Session | None:
        return self._manager.get(task["session_id"]) if task["session_id"] else None

    @staticmethod
    def _open(child: Session | None) -> Session:
        if not child:
            raise ValueError("Task session is not open.")
        return child

    async def _start(self, owner_id: str, tasks: list[dict], task: dict, parent, check_model: CheckModel) -> None:
        check_start(tasks, task, parent.cwd)
        check_start([*tasks, *await self._tasks_of_others(owner_id)], task, parent.cwd)
        task["cwd"] = parent.cwd
        provider = task.get("provider") or parent.provider
        effort = task.get("effort") or parent.effort
        await check_model(provider, task["model"])
        if is_plain(provider) and task["model"] not in PLAIN_MODELS:
            raise ValueError("This provider does not offer the Extreme tier.")
        task["status"] = "starting"
        await self._store.save_workflow(owner_id, tasks)
        try:
            child = await self._manager.create(parent.cwd, provider, task["model"], effort, "bypassPermissions")
            task["session_id"] = child.id
            task["status"] = "running"
            await self._store.save_workflow(owner_id, tasks)
            await self._manager.update(child.id, title=task["title"])
            await self._manager.turns.send(child.id, task_prompt(task, parent.cwd))
        except Exception:
            task["status"] = "interrupted"
            await self._store.save_workflow(owner_id, tasks)
            raise ValueError("Task interrupted during launch; inspect its session before retrying.") from None

    async def _tasks_of_others(self, owner_id: str) -> list[dict]:
        others = []
        for owner, plan in (await self._store.workflows()).items():
            if owner == owner_id:
                continue
            session = self._manager.get(owner)
            for entry in plan:
                cwd = entry.get("cwd") or (session.cwd if session else None)
                if cwd:
                    others.append({**entry, "cwd": cwd})
        return others

    def _permissions(self, child: Session | None) -> dict:
        return {"requests": self._manager.pending_permissions(self._open(child).id)}

    async def _answer(self, child: Session | None, body: dict) -> dict:
        """Only one explicit approval or denial; never alters persistent permissions."""
        child = self._open(child)
        request_id = text_field("request_id", body.get("request_id"))
        behavior = text_field("behavior", body.get("behavior"))
        message = body.get("message")
        if message is not None:
            message = text_field("message", message)
        try:
            await self._manager.turns.answer(child.id, request_id, behavior, message)
        except KeyError:
            raise ValueError("Permission request is no longer pending.") from None
        return self._permissions(child)

    def _inspect(self, task: dict, child: Session | None, cwd: str) -> dict:
        if not child:
            return {"task": task["title"], "state": task["status"], "result": task.get("result")}
        return {"task": task["title"], "state": child.state,
                "asking": self._manager.asking(child.id),
                "background_tasks": self._manager.background_tasks(child.id),
                "result": ownership_report({**task, "cwd": task.get("cwd") or cwd}, child.checkpoint)}

    @staticmethod
    async def _complete(task: dict, child: Session | None, cwd: str, review: object) -> None:
        if task["status"] not in ("running", "interrupted", "starting") or (child and child.state not in _ENDED):
            raise ValueError("Wait for the task session to finish before approving it.")
        if not isinstance(review, str) or len(review) > 4000:
            raise ValueError("Review notes must be at most 4,000 characters.")
        task.setdefault("cwd", cwd)
        if child:
            task["result"] = ownership_report(task, child.checkpoint)
        task["workspace_changes"] = await asyncio.to_thread(git_workspace_changes, task["cwd"])
        task["review"] = review
        task["status"] = "completed"

    @staticmethod
    def _reset(task: dict, child: Session | None) -> None:
        if task["status"] not in ("interrupted", "starting", "running") or (child and child.state not in ("stopped", "error")):
            raise ValueError("Stop the previous session before resetting a task.")
        task.update(status="pending", session_id=None)
        for field in ("result", "review", "workspace_changes"):
            task.pop(field, None)
