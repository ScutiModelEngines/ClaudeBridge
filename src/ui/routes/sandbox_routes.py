"""The Forge sandboxes a session can run in: the saved list, the key for Forge, and setup."""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.request_fields import json_body, text_field
from src.ui.sandbox import forge_settings, ssh_config
from src.ui.sandbox.place import WORKSPACE, Place
from src.ui.sandbox.setup import prepared


async def _call(work, *arguments):
    try:
        return await asyncio.to_thread(work, *arguments)
    except ValueError as error:
        raise BridgeError(400, str(error)) from None
    except OSError:
        raise BridgeError(503, "Unable to read or save the Forge settings.") from None


def _listing() -> dict:
    """`detected` are the ones that come only from the person's SSH config. Blocking."""
    saved = forge_settings.load()
    detected = [name for name in ssh_config.detected() if name not in saved["sandboxes"]]
    return {**saved, "sandboxes": [*saved["sandboxes"], *detected], "detected": detected}


async def _known_place(request: Request) -> Place:
    name = request.path_params["name"]
    if name not in (await _call(_listing))["sandboxes"]:
        raise BridgeError(404, "That sandbox is not in the list.")
    return Place(name, str(WORKSPACE))


async def sandboxes(request: Request) -> Response:
    return JSONResponse({**await _call(_listing), "key": await _call(forge_settings.public_key)})


async def add(request: Request) -> Response:
    body = await json_body(request, {"host", "port", "sandbox"})
    host, sandbox = (text_field(field, body.get(field)).strip() for field in ("host", "sandbox"))
    await _call(forge_settings.add, host, body.get("port"), sandbox)
    return JSONResponse(await _call(_listing), status_code=201)


async def remove(request: Request) -> Response:
    """Only the entry here; the sandbox and its files stay in Forge."""
    place = await _known_place(request)
    await _call(forge_settings.remove, place.sandbox)
    return JSONResponse(await _call(_listing))


async def set_up(request: Request) -> Response:
    """Connects, and installs Claude Code when the sandbox has another version or none."""
    place = await _known_place(request)
    answer = await prepared(place, update=True)
    return JSONResponse({"claude": answer.get("claude")})


def sandbox_routes() -> list[BaseRoute]:
    return [
        Route("/sandboxes", sandboxes),
        Route("/sandboxes", add, methods=["POST"]),
        Route("/sandboxes/{name}", remove, methods=["DELETE"]),
        Route("/sandboxes/{name}/setup", set_up, methods=["POST"]),
    ]
