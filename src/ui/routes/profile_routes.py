"""Project profiles over /web/api (feature 14): read, update and reset the profile of one project.

One object, one subject. The coordinator registers ``profile_routes()`` in ``src/ui/api.py`` beside the
other route groups; the mount applies the X-Bridge-UI header rule to the changing calls.

A project is named by its execution host and its canonical folder, both given by the caller. No folder
is walked and no sibling or parent profile is consulted.
"""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui import project_profiles
from src.ui.project_profiles import Identity
from src.ui.request_fields import json_body

_READ_FIELDS = {"cwd"}
_WRITE_FIELDS = {"host", "folder", "provider", "model", "effort", "auto", "mcps", "auto_compact"}
_RESET_FIELDS = {"host", "folder"}


async def _thread(work, *values: object) -> object:
    try:
        return await asyncio.to_thread(work, *values)
    except BridgeError:
        raise
    except OSError:
        raise BridgeError(503, "Unable to read or save the project profiles.") from None


def _names(body: dict) -> Identity:
    """The host and folder a write names, checked; the folder is canonicalized the way a session does."""
    host, folder = body.get("host"), body.get("folder")
    if not isinstance(host, str) or not host.strip():
        raise BridgeError(400, "host must name the project's execution host.")
    if not isinstance(folder, str) or not folder.strip():
        raise BridgeError(400, "folder must name the project folder.")
    profile = project_profiles.check({**body, "provider": body.get("provider", "codex"),
                                      "model": body.get("model", "default")})
    return Identity(host.strip(), profile.folder)


async def read(request: Request) -> Response:
    """The saved profile of the folder's project, or an empty row when it has none."""
    body = await json_body(request, _READ_FIELDS)
    cwd = body.get("cwd")
    if not isinstance(cwd, str) or not cwd.strip():
        raise BridgeError(400, "cwd must name the project folder.")
    return JSONResponse(await _thread(project_profiles.read, cwd))


async def update(request: Request) -> Response:
    """Create or replace the profile of one project. Running sessions are left alone."""
    body = await json_body(request, _WRITE_FIELDS)
    profile = project_profiles.check(body)
    await _thread(project_profiles.save, profile)
    return JSONResponse(await _thread(project_profiles.read_identity, Identity(profile.host, profile.folder)))


async def reset(request: Request) -> Response:
    """Forget the profile of one project. Running sessions are left alone."""
    identity = _names(await json_body(request, _RESET_FIELDS))
    if not await _thread(project_profiles.reset, identity):
        raise BridgeError(404, "This project has no saved profile.")
    return JSONResponse(await _thread(project_profiles.read_identity, identity))


def profile_routes() -> list[BaseRoute]:
    return [
        Route("/project-profile", read, methods=["POST"]),
        Route("/project-profile", update, methods=["PUT"]),
        Route("/project-profile", reset, methods=["DELETE"]),
    ]
