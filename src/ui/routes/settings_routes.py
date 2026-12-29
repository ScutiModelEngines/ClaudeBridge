"""The saved settings of the web UI, and the folder dialog that fills one of them."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.default_models import DEFAULT, load_default, offered
from src.errors import BridgeError
from src.server.folders import listing
from src.server.mode import SERVER
from src.tiers import ROOT
from src.ui.folder_dialog import pick_folder
from src.ui.providers.provider_ids import FREEMODELS_MODELS, in_use
from src.ui.recent_folders import RecentFolders
from src.ui.request_fields import folder_field, json_body, text_field
from src.ui.routes.freemodels_check import check_model
from src.ui.sandbox.folders import listing as sandbox_listing
from src.ui.sandbox.place import is_sandbox
from src.ui.store import DEFAULT_SETTINGS

if TYPE_CHECKING:
    from src.ui.store import Store


async def _default_folder() -> str:
    """The folder cli.bat offers (.defaultfolder), when it still exists."""
    def read() -> str:
        try:
            folder = (ROOT / ".defaultfolder").read_text(encoding="utf-8-sig").strip()
            return folder if folder and "\0" not in folder and Path(folder).is_dir() else ""
        except (OSError, ValueError):
            return ""
    return await asyncio.to_thread(read)


_AUTO = {"auto_provider", "auto_model"}


def _check_auto(provider: str, model: str) -> None:
    """Not whether the model is available now: Auto says so when it picks."""
    if bool(provider) != bool(model):
        raise BridgeError(400, "Choose both a provider and a model for Auto, or neither.")
    if provider and (provider == "freemodels") != (model in FREEMODELS_MODELS):
        raise BridgeError(400, "That provider does not have this model.")


class SettingsRoutes:
    def __init__(self, store: Store) -> None:
        self._store = store
        self._folders = RecentFolders(store)

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/settings", self.settings),
            Route("/settings", self.save, methods=["PUT"]),
            Route("/folder", self.folder, methods=["POST"]),
            Route("/recent-folders", self.remember_folder, methods=["POST"]),
        ]

    async def current(self) -> dict:
        settings = await self._store.settings()
        settings["default_provider"], settings["default_model"] = in_use(
            settings["default_provider"], settings["default_model"])
        # A default model saved with the provider (Connections) goes before the general one.
        provider = settings["default_provider"]
        default = await asyncio.to_thread(load_default, provider)
        if default:
            settings["default_model"] = default if provider == "freemodels" else DEFAULT
        else:
            settings["default_model"] = await asyncio.to_thread(offered, provider, settings["default_model"])
        if not settings["default_cwd"]:
            settings["default_cwd"] = await _default_folder()
        return settings

    async def settings(self, request: Request) -> Response:
        # `server`: the page then offers to sign out and to change the password.
        return JSONResponse({**await self.current(), "recent_folders": await self._folders.list(),
                             **({"server": True} if SERVER else {})})

    async def save(self, request: Request) -> Response:
        body = await json_body(request, set(DEFAULT_SETTINGS))
        for name, value in body.items():
            if name in _AUTO:
                body[name] = value if value == "" else text_field(name.removeprefix("auto_"), value)
                continue
            field = name.removeprefix("default_")
            body[name] = await folder_field(value, allow_empty=True) if field == "cwd" else text_field(field, value)
        if "default_provider" in body or "default_model" in body:
            current = await self.current()
            await check_model(request, body.get("default_provider", current["default_provider"]),
                                    body.get("default_model", current["default_model"]))
        if body.keys() & _AUTO:
            saved = {**await self._store.settings(), **body}
            _check_auto(saved["auto_provider"], saved["auto_model"])
        try:
            await self._store.save_settings(body)
        except OSError:
            raise BridgeError(503, "Unable to save UI settings.") from None
        return await self.settings(request)

    async def remember_folder(self, request: Request) -> Response:
        body = await json_body(request, {"cwd"})
        try:
            await self._folders.add(await folder_field(body.get("cwd")))
        except OSError:
            raise BridgeError(503, "Unable to save the recent folders.") from None
        return JSONResponse({"folders": await self._folders.list()})

    async def folder(self, request: Request) -> Response:
        body = await json_body(request, {"start", "name"})
        start = body.get("start", "")
        start = start if isinstance(start, str) and "\0" not in start else ""
        if is_sandbox(start):
            name = text_field("name", body.get("name", ""))
            return JSONResponse({"path": None, "listing": await sandbox_listing(start, name)})
        if SERVER:
            name = text_field("name", body.get("name", ""))
            return JSONResponse({"path": None, "listing": await asyncio.to_thread(listing, start, name)})
        path = await pick_folder(start)
        return JSONResponse({"path": path})
