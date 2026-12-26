"""Opens, lists, changes and closes sessions, and streams their events."""
from __future__ import annotations

import asyncio
import re
from dataclasses import asdict
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.default_models import offered
from src.errors import BridgeError
from src.ui.conversations.conversation_files import SESSION_ID
from src.ui.conversations.transcript import resume_info, saved_history
from src.ui.providers.provider_ids import (FREEMODELS_BY_TIER, FREEMODELS_MODELS, FREEMODELS_TIER, PLAIN_MODELS,
                                           PROVIDER_LABELS)
from src.ui.providers.provider_models import infer_provider, is_plain
from src.ui.providers.provider_status import usable
from src.ui.request_fields import CHOICES, folder_field, json_body, text_field, title_field
from src.ui.routes.event_response import EventResponse
from src.ui.routes.freemodels_check import check_model
from src.ui.routes.manager_calls import manager_call, session_of
from src.ui.sandbox.place import canonical, is_sandbox
from src.ui.session_policy import COMPACT_THRESHOLDS

if TYPE_CHECKING:
    from src.ui.routes.settings_routes import SettingsRoutes
    from src.ui.routes.workflow_routes import WorkflowRoutes
    from src.ui.sessions.session_manager import SessionManager

CREATE_FIELDS = {"cwd", "provider", "model", "effort", "permission_mode"}
UPDATE_FIELDS = {"cwd", "title", "provider", "model", "effort", "permission_mode", "auto", "auto_compact"}
CREATE_OPTIONAL = {"resume", "fork", "parent_id"}


class SessionRoutes:
    def __init__(self, manager: SessionManager, settings: SettingsRoutes, workflow: WorkflowRoutes) -> None:
        self._manager = manager
        self._settings = settings
        self._workflow = workflow

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/sessions", self.list),
            Route("/sessions", self.create, methods=["POST"]),
            Route("/sessions/{id}", self.get),
            Route("/sessions/{id}", self.update, methods=["PATCH"]),
            Route("/sessions/{id}", self.close, methods=["DELETE"]),
            Route("/sessions/{id}/events", self.events),
        ]

    async def list(self, request: Request) -> Response:
        return JSONResponse([{**asdict(session), "asking": self._manager.asking(session.id),
                              "background_tasks": self._manager.background_tasks(session.id)}
                             for session in self._manager.list()])

    async def create(self, request: Request) -> Response:
        body = await json_body(request, CREATE_FIELDS | CREATE_OPTIONAL)
        settings = await self._settings.current()
        resume = body.get("resume")
        if resume is not None and not SESSION_ID.fullmatch(text_field("resume", resume)):
            raise BridgeError(400, "Invalid resume session ID.")
        notice = title = None
        auto_title = False
        reading = asyncio.create_task(self._manager.conversations.closed_rows(resume, saved_history)) if resume is not None else None
        if resume is not None:
            derived, notice = await self._resume_fields(resume, settings)
            title, auto_title = derived.pop("title", None), derived.pop("auto_title", False)
            if body.get("fork") is True:
                title, auto_title = None, False
            body = {**derived, **body}
        fields = {field: body.get(field, settings[f"default_{field}"]) for field in CREATE_FIELDS}
        cwd = await folder_field(fields.pop("cwd"))
        fields = {name: text_field(name, value) for name, value in fields.items()}
        fields["model"] = await asyncio.to_thread(offered, fields["provider"], fields["model"])
        await check_model(request, fields["provider"], fields["model"])
        past = await reading if reading is not None else []
        session = await manager_call(
            self._manager.create(cwd=cwd, **fields, resume=resume, history=past, fork=body.get("fork") is True,
                                 parent_id=body.get("parent_id"), title=title, auto_title=auto_title),
            show_message=True)
        if notice:
            self._manager.notify(session.id, notice)
        return JSONResponse(asdict(session), status_code=201)

    async def _resume_fields(self, resume: str, settings: dict) -> tuple[dict, str | None]:
        """Settings a resumed conversation used before, and a notice when the provider changed. A provider that
        is down gives way to Codex, then to Claude, as in cli.bat."""
        info = await asyncio.to_thread(resume_info, resume)
        if info is None:
            return {}, None
        provider, tier = await asyncio.to_thread(infer_provider, info)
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
            if await usable(candidate):
                break
        if is_plain(candidate):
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
        return JSONResponse(asdict(session_of(self._manager, request)))

    async def update(self, request: Request) -> Response:
        current = session_of(self._manager, request)
        body = await json_body(request, UPDATE_FIELDS)
        fields = {}
        for field, value in body.items():
            if field == "auto" and not isinstance(value, bool):
                raise BridgeError(400, "auto must be true or false.")
            if field == "auto_compact":
                if type(value) is not int or value not in COMPACT_THRESHOLDS:
                    raise BridgeError(400, "Unsupported auto-compact threshold.")
                fields[field] = value
            elif field == "title":
                fields[field] = title_field(value)
            elif field == "cwd":
                fields[field] = await asyncio.to_thread(canonical, await folder_field(value))
                if (fields[field] != current.cwd and current.claude_session_id
                        and (is_sandbox(fields[field]) or is_sandbox(current.cwd))):
                    raise BridgeError(409, "This conversation is stored with its folder. Start a new session for an SSH connection or for another folder on it.")
            else:
                fields[field] = value if field == "auto" else text_field(field, value)
        provider_changed = "provider" in fields and fields["provider"] != current.provider
        model_changed = "model" in fields and fields["model"] != current.model
        target_provider = fields.get("provider", current.provider)
        if provider_changed and target_provider != "freemodels":
            # Like /bridge in the terminal: a provider that cannot be reached is an error, never a silent fallback.
            if not await usable(target_provider):
                raise BridgeError(409, f"{PROVIDER_LABELS[target_provider]} is not available right now.")
        target_auto = fields.get("auto", current.auto)
        if target_provider == "freemodels" and target_auto:
            if fields.get("auto") is True:
                raise BridgeError(400, "FreeRouter does not choose its tier automatically.")
            fields["auto"] = False
        if provider_changed or model_changed:
            model = await asyncio.to_thread(offered, target_provider, fields.get("model", current.model))
            if is_plain(target_provider):
                if model not in PLAIN_MODELS:
                    model = "opus"  # tierless API providers have no Extreme tier
            elif target_provider == "freemodels":
                if provider_changed and "model" not in fields:
                    model = FREEMODELS_BY_TIER.get(model, model)
            elif model in FREEMODELS_MODELS:
                model = FREEMODELS_TIER.get(model, "sonnet")
            await check_model(request, target_provider, model)
            if provider_changed:
                fields["provider"] = target_provider
            if model != current.model or "model" in fields:
                fields["model"] = model
        session = await manager_call(self._manager.update(current.id, **fields), conflict=True)
        return JSONResponse(asdict(session))

    async def close(self, request: Request) -> Response:
        await self._workflow.close_session(session_of(self._manager, request))
        return Response(status_code=204)

    async def events(self, request: Request) -> Response:
        session_id = session_of(self._manager, request).id
        last = request.headers.get("last-event-id", request.query_params.get("last"))
        try:
            if last is not None and not re.fullmatch(r"[0-9]+", last):
                raise ValueError
            last_seq = int(last) if last is not None else None
        except ValueError:
            raise BridgeError(400, "The event cursor must be a non-negative integer.") from None
        return EventResponse(self._manager.feed.subscribe(session_id, last_seq))
