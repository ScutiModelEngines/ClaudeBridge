"""Local web UI routes and the resumable session event stream."""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator

import anyio
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from src.errors import BridgeError
from src.tiers import ROOT
from src.ui.connections import ROUTERS, Connections
from src.ui.insights import recent_insights, diagnostics
from src.ui.launch import register_start_link
from src.ui.queries import (CHOICES, CREATE_FIELDS, FREEMODELS_BY_TIER, FREEMODELS_LABELS, FREEMODELS_MODELS,
                            FREEMODELS_TIER, MODELS, PLAIN_MODELS, PROVIDER_LABELS, UPDATE_FIELDS,
                            WORKFLOW_FIELDS, _MEDIA_TYPES, _NO_WINDOW, _SESSION_ID, _api_is_plain, _attachments,
                            _body, _cwd, _guess_provider, _history, _infer_provider, _is_open, _manager_call,
                            _media_file, _origin, _provider_models, _resume_info, _tier_models, _text, _title, _usable, _usable_cached,
                            pick_folder, saved_history)
from src.ui.runner import PROVIDERS
from src.ui.session_policy import COMPACT_THRESHOLDS, claude_dir
from src.ui.skills import discover_skills
from src.ui.store import DEFAULT_SETTINGS, Store
from src.ui.workflow import add_task, check_start, task_prompt, import_plan, ownership_report, git_workspace_changes
from src.mcp_servers.catalog import set_enabled, states_with_descriptors

if TYPE_CHECKING:
    from src.ui.runner import Session, SessionManager

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
NO_STORE = {"cache-control": "no-store"}


async def _freemodels_tiers(request: Request) -> list[dict]:
    """FreeRouter's tiers and named models with their availability; empty when it is not set up or does not answer."""
    try:
        return await request.app.state.freemodels.models()
    except BridgeError:
        return []


def _freemodels_tier_row(tiers: list[dict], model: str) -> dict | None:
    return next((row for row in tiers if row.get("id") == model), None)

class RequireUIHeader:
    """Require a header that cross-origin HTML forms cannot set."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] in MUTATING_METHODS:
            if dict(scope["headers"]).get(b"x-bridge-ui") != b"1":
                error = BridgeError(403, "The X-Bridge-UI header is required.")
                await JSONResponse(error.body(), error.status)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class UIStaticFiles(StaticFiles):
    async def check_config(self) -> None:
        """Allow the bridge to run before the web files are installed."""

    async def get_response(self, path: str, scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            response = PlainTextResponse("ClaudeBridge web UI file not found.", status_code=404)
        response.headers.update(NO_STORE)
        return response


class EventResponse(StreamingResponse):
    """Stop and close the event iterator when either side disconnects."""

    def __init__(self, events: AsyncIterator[dict]) -> None:
        self.events = events
        super().__init__(_event_frames(events), media_type="text/event-stream", headers=NO_STORE)

    async def __call__(self, scope, receive, send) -> None:
        try:
            async with anyio.create_task_group() as group:
                async def stream() -> None:
                    try:
                        await self.stream_response(send)
                    except OSError:
                        pass  # ASGI servers can report a closed connection while sending.
                    finally:
                        group.cancel_scope.cancel()

                group.start_soon(stream)
                await self.listen_for_disconnect(receive)
                group.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    close = getattr(self.events, "aclose", None)
                    if close is not None:
                        await close()


async def _event_frames(events: AsyncIterator[dict]) -> AsyncIterator[bytes]:
    loop = asyncio.get_running_loop()
    next_ping = loop.time() + 15
    pending = None
    try:
        while True:
            pending = pending or asyncio.ensure_future(anext(events))
            ready, _ = await asyncio.wait({pending}, timeout=max(0, next_ping - loop.time()))
            if loop.time() >= next_ping:
                next_ping = loop.time() + 15
                yield b": ping\n\n"
            if ready:
                finished, pending = pending, None
                try:
                    event = finished.result()
                except StopAsyncIteration:
                    return
                yield f"id: {event['seq']}\ndata: {json.dumps(event)}\n\n".encode()
    finally:
        if pending is not None:
            with anyio.CancelScope(shield=True):
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)




async def _default_folder() -> str:
    """The folder cli.bat offers (.defaultfolder), when it still exists."""
    def read() -> str:
        try:
            folder = (ROOT / ".defaultfolder").read_text(encoding="utf-8-sig").strip()
            return folder if folder and "\0" not in folder and Path(folder).is_dir() else ""
        except (OSError, ValueError):
            return ""
    return await asyncio.to_thread(read)



class UIApi:
    def __init__(self, manager: SessionManager, store: Store) -> None:
        self.manager = manager
        self.store = store
        self._stop_lock = asyncio.Lock()
        self._workflow_lock = asyncio.Lock()
        self._stopping: asyncio.Task[None] | None = None

    async def repair_models(self) -> None:
        """Sessions saved by an older version can hold a model id in place of its tier."""
        for session in self.manager.list():
            if session.provider == "freemodels":
                if session.model in FREEMODELS_BY_TIER:
                    session.model = FREEMODELS_BY_TIER[session.model]
                continue
            if session.model not in MODELS:
                tiers = await asyncio.to_thread(_tier_models, session.provider)
                session.model = next((tier for tier in ("sonnet", *MODELS) if tiers.get(tier) == session.model), None) \
                    or next((tier for tier in PLAIN_MODELS if tier in session.model), "sonnet")

    async def _check_model(self, request: Request, provider: str, model: str) -> None:
        """FreeRouter has its own model ids and only serves the ones that are available now."""
        if provider == "freemodels":
            if model not in FREEMODELS_MODELS:
                raise BridgeError(400, "Choose a supported FreeRouter model.")
            row = _freemodels_tier_row(await request.app.state.freemodels.models(), model)
            if not row or not row.get("available"):
                label = FREEMODELS_LABELS.get(model, model)
                raise BridgeError(409, f"FreeRouter has no route for {label} right now.")
        elif model in FREEMODELS_MODELS:
            raise BridgeError(400, "That model belongs to FreeRouter.")

    def _session(self, request: Request) -> Session:
        session = self.manager.get(request.path_params["id"])
        if session is None:
            raise BridgeError(404, "Session not found.")
        return session

    async def sessions(self, request: Request) -> Response:
        return JSONResponse([{**asdict(session), "asking": self.manager.asking(session.id),
                              "background_tasks": self.manager.background_tasks(session.id)}
                             for session in self.manager.list()])

    async def create(self, request: Request) -> Response:
        body = await _body(request, CREATE_FIELDS | {"resume", "fork"})
        settings = await self._settings()
        resume = body.get("resume")
        if resume is not None and not _SESSION_ID.fullmatch(_text("resume", resume)):
            raise BridgeError(400, "Invalid resume session ID.")
        notice = title = None
        auto_title = False
        # The saved conversation is read while the provider checks run.
        reading = asyncio.create_task(asyncio.to_thread(saved_history, resume)) if resume is not None else None
        if resume is not None:
            derived, notice = await self._resume_fields(resume, settings)
            title, auto_title = derived.pop("title", None), derived.pop("auto_title", False)
            if body.get("fork") is True:
                title, auto_title = None, False
            body = {**derived, **body}
        fields = {field: body.get(field, settings[f"default_{field}"]) for field in CREATE_FIELDS}
        cwd = await _cwd(fields.pop("cwd"))
        fields = {name: _text(name, value) for name, value in fields.items()}
        await self._check_model(request, fields["provider"], fields["model"])
        past = await reading if reading is not None else []
        session = await _manager_call(self.manager.create(cwd=cwd, **fields, resume=resume, history=past, fork=body.get("fork") is True, title=title, auto_title=auto_title), show_message=True)
        if notice:
            self.manager.notify(session.id, notice)
        return JSONResponse(asdict(session), status_code=201)

    async def _resume_fields(self, resume: str, settings: dict) -> tuple[dict, str | None]:
        """Settings a resumed conversation used before, and a notice when the provider changed. A provider that
        is down gives way to Codex, then to Claude, as in cli.bat."""
        info = await asyncio.to_thread(_resume_info, resume)
        if info is None:
            return {}, None
        provider, tier = await asyncio.to_thread(_infer_provider, info)
        if provider == "freemodels":
            # A saved FreeRouter session keeps its provider and tier; it never falls back to another one.
            if tier not in FREEMODELS_MODELS:
                raise BridgeError(409, "The saved FreeRouter tier could not be recovered.")
            fields = {"provider": "freemodels", "model": tier, "title": info.get("title"), "auto_title": info.get("auto_title") is True}
            if info["cwd"]:
                fields["cwd"] = info["cwd"]
            if info["permission_mode"] in CHOICES["permission_mode"]:
                fields["permission_mode"] = info["permission_mode"]
            return fields, None
        wanted = provider or settings["default_provider"]
        tier = tier or settings["default_model"]
        for candidate in dict.fromkeys([wanted, "codex", "claude"]):
            if await _usable(candidate):
                break
        if _api_is_plain(candidate):
            if tier not in PLAIN_MODELS:
                tier = "opus"  # tierless API providers have no Extreme tier
        fields = {"provider": candidate, "model": tier, "title": info.get("title"), "auto_title": info.get("auto_title") is True}
        if info["cwd"]:
            fields["cwd"] = info["cwd"]
        if info["permission_mode"] in CHOICES["permission_mode"]:
            fields["permission_mode"] = info["permission_mode"]
        notice = None
        if candidate != wanted:
            notice = f"{PROVIDER_LABELS[wanted]} is not available. Continuing on {PROVIDER_LABELS[candidate]}."
        return fields, notice

    async def get(self, request: Request) -> Response:
        return JSONResponse(asdict(self._session(request)))

    async def update(self, request: Request) -> Response:
        current = self._session(request)
        body = await _body(request, UPDATE_FIELDS)
        fields = {}
        for field, value in body.items():
            if field == "auto" and not isinstance(value, bool):
                raise BridgeError(400, "auto must be true or false.")
            if field == "auto_compact":
                if type(value) is not int or value not in COMPACT_THRESHOLDS:
                    raise BridgeError(400, "Unsupported auto-compact threshold.")
                fields[field] = value
            elif field == "title":
                fields[field] = _title(value)
            elif field == "cwd":
                fields[field] = str(Path(await _cwd(value)).resolve())
            else:
                fields[field] = value if field == "auto" else _text(field, value)
        provider_changed = "provider" in fields and fields["provider"] != current.provider
        model_changed = "model" in fields and fields["model"] != current.model
        target_provider = fields.get("provider", current.provider)
        if provider_changed and target_provider != "freemodels":
            # Like /bridge in the terminal: a provider that cannot be reached is an error, never a silent fallback.
            if not await _usable(target_provider):
                raise BridgeError(409, f"{PROVIDER_LABELS[target_provider]} is not available right now.")
        target_auto = fields.get("auto", current.auto)
        if target_provider == "freemodels" and target_auto:
            if fields.get("auto") is True:
                raise BridgeError(400, "FreeRouter does not choose its tier automatically.")
            fields["auto"] = False
        if provider_changed or model_changed:
            model = fields.get("model", current.model)
            if _api_is_plain(target_provider):
                if model not in PLAIN_MODELS:
                    model = "opus"  # tierless API providers have no Extreme tier
            elif target_provider == "freemodels":
                if provider_changed and "model" not in fields:
                    model = FREEMODELS_BY_TIER.get(current.model, current.model)
            elif model in FREEMODELS_MODELS:
                model = FREEMODELS_TIER.get(model, "sonnet")
            await self._check_model(request, target_provider, model)
            if provider_changed:
                fields["provider"] = target_provider
            if model != current.model or "model" in fields:
                fields["model"] = model
        session = await _manager_call(self.manager.update(current.id, **fields), conflict=True)
        return JSONResponse(asdict(session))

    async def _workflow_owner(self, parent) -> str:
        # Preserve existing plans keyed by web tab ID; new plans follow the Claude conversation.
        if await self.store.workflow(parent.id):
            return parent.id
        conversation = getattr(parent, "claude_session_id", None)
        return "terminal-" + conversation if conversation else parent.id

    async def workflow(self, request: Request) -> Response:
        parent = self._session(request)
        async with self._workflow_lock:
            return JSONResponse(await self.store.workflow(await self._workflow_owner(parent)))

    async def workflow_change(self, request: Request) -> Response:
        parent = self._session(request)
        body = await _body(request, WORKFLOW_FIELDS)
        return await self._change_workflow(parent, body, request)

    async def terminal_workflow(self, request: Request) -> Response:
        """Native CLI parent: do not launch or resume its conversation in the web process."""
        session_id = request.path_params["id"]
        if not _SESSION_ID.fullmatch(session_id):
            raise BridgeError(400, "Invalid conversation ID.")
        body = await _body(request, WORKFLOW_FIELDS)
        info = await asyncio.to_thread(_resume_info, session_id)
        if not info or not info.get("cwd"):
            raise BridgeError(404, "No saved terminal conversation. Send a prompt first.")
        cwd = await _cwd(info["cwd"])
        provider = _text("provider", body.pop("provider", None))
        effort = _text("effort", body.pop("effort", "medium"))
        # Task sessions always run with bypass permissions, whatever the caller sends.
        from types import SimpleNamespace
        current = next((session for session in self.manager.list() if session.claude_session_id == session_id), None)
        parent = SimpleNamespace(id=current.id if current else "terminal-" + session_id, cwd=cwd, provider=provider,
                                 effort=effort, permission_mode="bypassPermissions", claude_session_id=session_id)
        if body.get("action") == "list":
            async with self._workflow_lock:
                return JSONResponse(await self.store.workflow(await self._workflow_owner(parent)))
        return await self._change_workflow(parent, body, request)

    async def _change_workflow(self, parent, body: dict, request: Request) -> Response:
        async with self._workflow_lock:
            owner_id = await self._workflow_owner(parent)
            tasks = await self.store.workflow(owner_id)
            action = body.get("action")
            try:
                if action == "add":
                    tasks.append(add_task(tasks, body, parent.cwd))
                elif action == "import":
                    tasks = import_plan(tasks, body.get("plan"), parent.cwd)
                else:
                    task = next((t for t in tasks if t["id"] == body.get("task_id")), None)
                    if task is None:
                        raise ValueError("Task not found.")
                    if action == "start":
                        check_start(tasks, task, parent.cwd)
                        plans = await self.store.workflows()
                        others = []
                        for owner, plan in plans.items():
                            if owner == owner_id:
                                continue
                            parent_session = self.manager.get(owner)
                            for entry in plan:
                                cwd = entry.get("cwd") or (parent_session.cwd if parent_session else None)
                                if cwd:
                                    others.append({**entry, "cwd": cwd})
                        check_start([*tasks, *others], task, parent.cwd)
                        task["cwd"] = parent.cwd
                        provider = task.get("provider") or parent.provider
                        effort = task.get("effort") or parent.effort
                        await self._check_model(request, provider, task["model"])
                        if _api_is_plain(provider) and task["model"] not in PLAIN_MODELS:
                            raise ValueError("This provider does not offer the Extreme tier.")
                        task["status"] = "starting"
                        await self.store.save_workflow(owner_id, tasks)
                        try:
                            child = await self.manager.create(parent.cwd, provider, task["model"],
                                                              effort, "bypassPermissions")
                            task["session_id"] = child.id
                            task["status"] = "running"
                            await self.store.save_workflow(owner_id, tasks)
                            await self.manager.update(child.id, title=task["title"])
                            await self.manager.send(child.id, task_prompt(task, parent.cwd))
                        except Exception:
                            task["status"] = "interrupted"
                            await self.store.save_workflow(owner_id, tasks)
                            raise ValueError("Task interrupted during launch; inspect its session before retrying.") from None
                    elif action in ("permissions", "permission"):
                        child = self.manager.get(task["session_id"]) if task["session_id"] else None
                        if not child:
                            raise ValueError("Task session is not open.")
                        if action == "permissions":
                            return JSONResponse({"requests": self.manager.pending_permissions(child.id)})
                        request_id = _text("request_id", body.get("request_id"))
                        behavior = _text("behavior", body.get("behavior"))
                        message = body.get("message")
                        if message is not None:
                            message = _text("message", message)
                        # Only one explicit approval or denial; never alter persistent permissions.
                        try:
                            await self.manager.answer(child.id, request_id, behavior, message)
                        except KeyError:
                            raise ValueError("Permission request is no longer pending.") from None
                        return JSONResponse({"requests": self.manager.pending_permissions(child.id)})
                    elif action == "inspect":
                        child = self.manager.get(task["session_id"]) if task["session_id"] else None
                        if child:
                            return JSONResponse({"task": task["title"], "state": child.state,
                                                 "asking": self.manager.asking(child.id),
                                                 "background_tasks": self.manager.background_tasks(child.id),
                                                 "result": ownership_report({**task, "cwd": task.get("cwd") or parent.cwd}, child.checkpoint)})
                        return JSONResponse({"task": task["title"], "state": task["status"], "result": task.get("result")})
                    elif action == "stop":
                        child = self.manager.get(task["session_id"]) if task["session_id"] else None
                        if not child:
                            raise ValueError("Task session is not open.")
                        await self.manager.stop(child.id)
                    elif action == "complete":
                        child = self.manager.get(task["session_id"]) if task["session_id"] else None
                        if task["status"] not in ("running", "interrupted", "starting") or (child and child.state not in ("idle", "stopped", "error")):
                            raise ValueError("Wait for the task session to finish before approving it.")
                        review = body.get("review", "")
                        if not isinstance(review, str) or len(review) > 4000:
                            raise ValueError("Review notes must be at most 4,000 characters.")
                        task.setdefault("cwd", parent.cwd)
                        if child:
                            task["result"] = ownership_report(task, child.checkpoint)
                        task["workspace_changes"] = await asyncio.to_thread(git_workspace_changes, task["cwd"])
                        task["review"] = review
                        task["status"] = "completed"
                    elif action == "reset":
                        child = self.manager.get(task["session_id"]) if task["session_id"] else None
                        if task["status"] not in ("interrupted", "starting", "running") or (child and child.state not in ("stopped", "error")):
                            raise ValueError("Stop the previous session before resetting a task.")
                        task.update(status="pending", session_id=None)
                        for field in ("result", "review", "workspace_changes"):
                            task.pop(field, None)
                    else:
                        raise ValueError("Unsupported workflow action.")
                await self.store.save_workflow(owner_id, tasks)
            except ValueError as error:
                raise BridgeError(409, str(error)) from None
        return JSONResponse(tasks)

    async def close(self, request: Request) -> Response:
        session = self._session(request)
        async with self._workflow_lock:
            for owner, tasks in (await self.store.workflows()).items():
                changed = False
                for task in tasks:
                    if task.get("session_id") == session.id and task.get("status") in ("starting", "running", "interrupted"):
                        task.setdefault("cwd", session.cwd)
                        task["result"] = ownership_report(task, session.checkpoint)
                        task["status"] = "interrupted"
                        changed = True
                if changed:
                    await self.store.save_workflow(owner, tasks)
            await _manager_call(self.manager.close(session.id))
        return Response(status_code=204)

    async def message(self, request: Request) -> Response:
        session_id = self._session(request).id
        body = await _body(request, {"text", "attachments", "queue"})
        text = _text("text", body.get("text"))
        if not text.strip():
            raise BridgeError(400, "Expected non-empty message text.")
        attachments = _attachments(body.get("attachments", []))
        queue = body.get("queue")
        if queue is not None and not isinstance(queue, bool):
            raise BridgeError(400, "queue must be true or false.")
        # With `queue` the composer may also send while a turn runs.
        operation = (self.manager.send(session_id, text, attachments) if queue is None
                     else self.manager.add(session_id, text, attachments, queue))
        await _manager_call(operation, conflict=True)
        return Response(status_code=204)

    async def unqueue(self, request: Request) -> Response:
        self.manager.unqueue(self._session(request).id, request.path_params["item"])
        return Response(status_code=204)

    async def steer(self, request: Request) -> Response:
        await _manager_call(self.manager.steer(self._session(request).id, request.path_params["item"]), show_message=True)
        return Response(status_code=204)

    async def rewind(self, request: Request) -> Response:
        session_id = self._session(request).id
        body = await _body(request, {"message_id"})
        message_id = _text("message_id", body.get("message_id"))
        text = await _manager_call(self.manager.rewind(session_id, message_id), show_message=True)
        return JSONResponse({"text": text})

    async def edit(self, request: Request) -> Response:
        session_id = self._session(request).id
        body = await _body(request, {"message_id", "text", "attachments"})
        message_id = _text("message_id", body.get("message_id"))
        text = _text("text", body.get("text"))
        if not text.strip():
            raise BridgeError(400, "Expected non-empty message text.")
        attachments = _attachments(body.get("attachments", []))
        await _manager_call(self.manager.edit(session_id, message_id, text, attachments), show_message=True)
        return Response(status_code=204)

    async def stop(self, request: Request) -> Response:
        await _manager_call(self.manager.stop(self._session(request).id))
        return Response(status_code=204)

    async def permission(self, request: Request) -> Response:
        session_id = self._session(request).id
        body = await _body(request, {"request_id", "behavior", "message", "apply_suggestion"})
        request_id = _text("request_id", body.get("request_id"))
        behavior = _text("behavior", body.get("behavior"))
        message = body.get("message")
        if message is not None:
            message = _text("message", message)
        apply_suggestion = body.get("apply_suggestion", False)
        if not request_id.strip() or not isinstance(apply_suggestion, bool):
            raise BridgeError(400, "Expected a request ID and a boolean apply_suggestion flag.")
        await _manager_call(self.manager.answer(session_id, request_id, behavior, message, apply_suggestion))
        return Response(status_code=204)

    async def events(self, request: Request) -> Response:
        session_id = self._session(request).id
        last = request.headers.get("last-event-id", request.query_params.get("last"))
        try:
            if last is not None and not re.fullmatch(r"[0-9]+", last):
                raise ValueError
            last_seq = int(last) if last is not None else None
        except ValueError:
            raise BridgeError(400, "The event cursor must be a non-negative integer.") from None
        return EventResponse(self.manager.subscribe(session_id, last_seq))

    async def skills(self, request: Request) -> Response:
        cwd = request.query_params.get("cwd") or None
        return JSONResponse(await asyncio.to_thread(discover_skills, cwd))

    async def providers(self, request: Request) -> Response:
        rows = []
        selectable = [provider for provider in PROVIDERS if provider not in ROUTERS and provider != "freemodels"]
        ready = dict(zip(selectable, await asyncio.gather(*(_usable_cached(provider) for provider in selectable))))
        for provider in PROVIDERS:
            models, labels = await asyncio.to_thread(_provider_models, provider)
            # Keep model labels for existing direct sessions, but no longer offer these sources as choices.
            row = {"id": provider, "label": PROVIDER_LABELS[provider], "models": models, "model_labels": labels,
                   "selectable": provider not in ROUTERS}
            if provider in ready:
                row["usable"] = ready[provider]
            if provider == "freemodels":
                tiers = await _freemodels_tiers(request)
                if tiers:  # the live list, already ordered; pickers offer tiers and pinned models only
                    row["models"] = [item["id"] for item in tiers if "id" in item and item.get("group", 0) < 2]
                    row["model_labels"] = {item["id"]: item.get("label", item["id"]) for item in tiers if "id" in item}
                    row["model_groups"] = {item["id"]: item.get("group", 0) for item in tiers if "id" in item}
                available = {item.get("id") for item in tiers if item.get("available")}
                row["unavailable_models"] = [model for model in row["models"] if model not in available]
                row["usable"] = bool(available)
            rows.append(row)
        return JSONResponse(rows)

    async def _settings(self) -> dict:
        settings = await self.store.settings()
        if not settings["default_cwd"]:
            settings["default_cwd"] = await _default_folder()
        return settings

    async def settings(self, request: Request) -> Response:
        return JSONResponse(await self._settings())

    async def insights(self, request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(recent_insights, claude_dir("projects")))

    async def diagnostics(self, request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(diagnostics, ROOT, claude_dir("projects")))

    async def history(self, request: Request) -> Response:
        known = {session.claude_session_id for session in self.manager.list() if session.claude_session_id}
        return JSONResponse(await asyncio.to_thread(_history, known))

    @staticmethod
    def _require_browser(request: Request) -> None:
        """Lifecycle calls are for the web UI only; a session calling them would kill itself mid-task."""
        if not request.headers.get("origin"):
            raise BridgeError(403, "Only the web UI can restart or stop the bridge.")

    def _ensure_idle(self) -> None:
        """Restarting or stopping while a turn runs would kill it mid-task, including the caller's own session."""
        if any(session.state in ("requesting", "streaming", "waiting_permission")
               for session in self.manager.list()):
            raise BridgeError(409, "A session is still working. Wait for it to finish or stop it first.")

    async def stop_soon(self) -> None:
        """Close every session and exit, a moment after the answer left. The marker lets setup.bat close without a
        pause."""
        async def stop() -> None:
            await asyncio.sleep(0.3)
            await self.manager.shutdown()
            os._exit(0)
        async with self._stop_lock:
            if self._stopping is not None:
                return
            try:
                await asyncio.to_thread((ROOT / ".bridge.restart").write_text, "restart", encoding="ascii")
            except OSError:
                pass  # a visible terminal then shows its pause once
            self._stopping = asyncio.create_task(stop())

    async def stop_bridge(self, request: Request) -> Response:
        """Stop the whole bridge, as Ctrl+C in its terminal does. Answers the link that starts it again, or null."""
        self._require_browser(request)
        self._ensure_idle()
        link = await asyncio.to_thread(register_start_link, request.url.port or 29654)
        await self.stop_soon()
        return JSONResponse({"start": link})

    async def restart_bridge(self, request: Request) -> Response:
        """Stop the bridge and start it again in the background, on the current code."""
        self._require_browser(request)
        self._ensure_idle()
        await self._relaunch(request.url.port or 29654, "Unable to restart the bridge.", "-NoUpdate")
        return Response(status_code=204)

    async def update_status(self, request: Request) -> Response:
        """Whether a newer release exists, asked of tools/update.ps1 so that the download rules stay in one place."""
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "update.ps1"),
                "-Check", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW)
            async with asyncio.timeout(60):
                stdout, _ = await process.communicate()
        except (OSError, TimeoutError):
            raise BridgeError(503, "Unable to check for an update.") from None
        text = stdout.decode("utf-8", "replace").strip()
        if process.returncode not in (0, 2):
            raise BridgeError(502, text or "Unable to check for an update.")
        return JSONResponse({"available": process.returncode == 2, "message": text})

    async def update_apply(self, request: Request) -> Response:
        """Update and start again."""
        self._require_browser(request)
        self._ensure_idle()
        await self._relaunch(request.url.port or 29654, "Unable to start the update.")
        return Response(status_code=204)

    async def _relaunch(self, port: int, failure: str, *switches: str) -> None:
        """A detached script waits for this process to end, so it survives it, then starts the bridge again."""
        script = ROOT / "tools" / "apply-update.ps1"
        flags = 0x00000200 | 0x08000000 if os.name == "nt" else 0  # new group, hidden console
        try:
            await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Port", str(port), *switches,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=flags)
        except OSError:
            raise BridgeError(503, failure) from None
        await self.stop_soon()

    async def update_log(self, request: Request) -> Response:
        """What the last update said, once; the page reads it when the bridge is back."""
        log = ROOT / ".update.log"
        try:
            text = await asyncio.to_thread(log.read_text, encoding="utf-8-sig")
            await asyncio.to_thread(log.unlink)
        except OSError:
            text = ""
        return JSONResponse({"log": text.strip()})

    async def delete_history(self, request: Request) -> Response:
        """Move a saved conversation to the Recycle Bin, as cli.bat's list does."""
        session_id = request.path_params["id"]
        if not _SESSION_ID.fullmatch(session_id):
            raise BridgeError(400, "Invalid conversation ID.")
        if any(session.claude_session_id == session_id for session in self.manager.list()):
            raise BridgeError(409, "A session here has this conversation. Close that session first.")
        found = await asyncio.to_thread(lambda: next(claude_dir("projects").glob(f"*/{session_id}.jsonl"), None))
        if found is None:
            raise BridgeError(404, "Conversation not found.")
        if await asyncio.to_thread(_is_open, session_id):
            raise BridgeError(409, "Not deleted: it is open in a running session. Close that one first.")
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "recycle.ps1"),
                "-Transcript", str(found), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=_NO_WINDOW)
            code = await asyncio.wait_for(process.wait(), timeout=60)
        except (OSError, TimeoutError):
            raise BridgeError(503, "Unable to move the conversation to the Recycle Bin.") from None
        if code != 0:
            raise BridgeError(503, "Not deleted: the Recycle Bin refused it.")
        return Response(status_code=204)

    async def folder(self, request: Request) -> Response:
        body = await _body(request, {"start"})
        start = body.get("start", "")
        path = await pick_folder(start if isinstance(start, str) and "\0" not in start else "")
        return JSONResponse({"path": path})

    async def test(self, request: Request) -> Response:
        """Check a provider (no model: is it reachable) or one of its models (a one-word answer through Claude Code)."""
        body = await _body(request, {"provider", "model"})
        provider = _text("provider", body.get("provider"))
        if provider == "freemodels":
            try:
                tiers = await request.app.state.freemodels.models()
            except BridgeError as error:
                return JSONResponse({"ok": False, "message": error.message})
            if "model" not in body:
                ok = any(item.get("available") for item in tiers)
                return JSONResponse({"ok": ok, "message": "FreeRouter is available." if ok else "FreeRouter has no free route right now."})
            model = _text("model", body["model"])
            if model not in FREEMODELS_MODELS:
                raise BridgeError(400, "Choose a supported FreeRouter model.")
            row = _freemodels_tier_row(tiers, model)
            if not row or not row.get("available"):
                label = FREEMODELS_LABELS.get(model, model)
                return JSONResponse({"ok": False, "message": f"FreeRouter has no route for {label} right now."})
            ok, message = await self.manager.probe(provider, model)
            return JSONResponse({"ok": ok, "message": message})
        if "model" not in body:
            ok = await _usable(provider)
            return JSONResponse({"ok": ok, "message": f"{PROVIDER_LABELS[provider]} is " + ("available." if ok else "not available.")})
        ok, message = await self.manager.probe(provider, _text("model", body["model"]))
        return JSONResponse({"ok": ok, "message": message})

    async def save_settings(self, request: Request) -> Response:
        body = await _body(request, set(DEFAULT_SETTINGS))
        for name, value in body.items():
            field = name.removeprefix("default_")
            body[name] = await _cwd(value, allow_empty=True) if field == "cwd" else _text(field, value)
        if "default_provider" in body or "default_model" in body:
            current = await self._settings()
            await self._check_model(request, body.get("default_provider", current["default_provider"]),
                                    body.get("default_model", current["default_model"]))
        try:
            await self.store.save_settings(body)
        except OSError:
            raise BridgeError(503, "Unable to save UI settings.") from None
        return await self.settings(request)

    async def mcp_list(self, request: Request) -> Response:
        servers = await states_with_descriptors()
        return JSONResponse({"servers": servers})

    async def media(self, request: Request) -> Response:
        """Serve one file from <bridge dir>/media: a plain file name, an allowed suffix,
        matching content type, nosniff and range requests. Anything else is 404."""
        name = request.path_params["name"]
        file = _media_file(name)
        if file is None or not await asyncio.to_thread(file.is_file):
            raise BridgeError(404, "Media file not found.")
        return FileResponse(file, media_type=_MEDIA_TYPES[file.suffix[1:].lower()],
                            headers={"x-content-type-options": "nosniff"})

    async def file(self, request: Request) -> Response:
        """Download a file inside the session folder, named by a relative path or a model's sandbox link."""
        session = self._session(request)
        name = request.query_params.get("path", "").replace("\\", "/")
        if name.startswith("sandbox:"):
            name = name[len("sandbox:"):]
        name = name.removeprefix("/mnt/data/").lstrip("/")
        root = Path(session.cwd).resolve()
        if name and ".." not in Path(name).parts:
            for candidate in (root / name, root / Path(name).name):
                try:
                    file = candidate.resolve()
                except (OSError, ValueError):
                    continue
                if file.is_relative_to(root) and await asyncio.to_thread(file.is_file):
                    return FileResponse(file, filename=file.name, headers={"x-content-type-options": "nosniff"})
        raise BridgeError(404, "File not found.")

    async def mcp_switch(self, request: Request) -> Response:
        body = await _body(request, {"enabled"})
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise BridgeError(400, "enabled must be true or false.")
        server_id = request.path_params["id"]
        try:
            await asyncio.to_thread(set_enabled, server_id, enabled)
        except KeyError:
            raise BridgeError(404, "MCP server not found.") from None
        except OSError:
            raise BridgeError(503, "Unable to save the MCP server switch.") from None
        return JSONResponse({"servers": await states_with_descriptors()})


def ui_routes(api: UIApi, web_dir: Path, next_dir: Path | None = None) -> list[BaseRoute]:
    static = UIStaticFiles(directory=web_dir, html=True, check_dir=False)

    async def index(request: Request) -> Response:
        # The page loads api/ and ./*.js relative to /web/, so /web itself must redirect.
        return RedirectResponse("/web/", status_code=307, headers=NO_STORE)

    routes: list[BaseRoute] = [
        Mount("/web/api", routes=[
            Route("/sessions", api.sessions),
            Route("/sessions", api.create, methods=["POST"]),
            Route("/sessions/{id}", api.get),
            Route("/sessions/{id}/workflow", api.workflow),
            Route("/sessions/{id}/workflow", api.workflow_change, methods=["POST"]),
            Route("/terminal/{id}/workflow", api.terminal_workflow, methods=["POST"]),
            Route("/sessions/{id}", api.update, methods=["PATCH"]),
            Route("/sessions/{id}", api.close, methods=["DELETE"]),
            Route("/sessions/{id}/message", api.message, methods=["POST"]),
            Route("/sessions/{id}/rewind", api.rewind, methods=["POST"]),
            Route("/sessions/{id}/edit", api.edit, methods=["POST"]),
            Route("/sessions/{id}/waiting/{item}", api.unqueue, methods=["DELETE"]),
            Route("/sessions/{id}/waiting/{item}/steer", api.steer, methods=["POST"]),
            Route("/sessions/{id}/stop", api.stop, methods=["POST"]),
            Route("/sessions/{id}/permission", api.permission, methods=["POST"]),
            Route("/sessions/{id}/events", api.events),
            Route("/sessions/{id}/file", api.file),
            Route("/skills", api.skills),
            Route("/providers", api.providers),
            *Connections().routes(),
            Route("/settings", api.settings),
            Route("/settings", api.save_settings, methods=["PUT"]),
            Route("/mcp", api.mcp_list),
            Route("/mcp/{id}", api.mcp_switch, methods=["PUT"]),
            Route("/folder", api.folder, methods=["POST"]),
            Route("/test", api.test, methods=["POST"]),
            Route("/media/{name}", api.media),
            Route("/history", api.history),
            Route("/insights", api.insights),
            Route("/diagnostics", api.diagnostics),
            Route("/stop", api.stop_bridge, methods=["POST"]),
            Route("/restart", api.restart_bridge, methods=["POST"]),
            Route("/update", api.update_status),
            Route("/update", api.update_apply, methods=["POST"]),
            Route("/update/log", api.update_log),
            Route("/history/{id}", api.delete_history, methods=["DELETE"]),
        ], middleware=[Middleware(RequireUIHeader)]),
        Route("/web", index),
    ]

    if next_dir is not None:
        next_static = UIStaticFiles(directory=next_dir, html=True, check_dir=False)

        async def next_index(request: Request) -> Response:
            return RedirectResponse("/web/next/", status_code=307, headers=NO_STORE)

        routes.extend([
            Route("/web/next", next_index),
            Mount("/web/next", app=next_static),
        ])

    routes.append(Mount("/web", app=static))

    return routes

