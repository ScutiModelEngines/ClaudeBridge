"""The SSH connections a session can run on: the saved list, the key for their servers, a check and setup."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from functools import partial

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.request_fields import json_body, text_field
from src.ui.sandbox import forge_settings, ssh_config
from src.ui.sandbox.connection import ask
from src.ui.sandbox.forge_settings import Connection
from src.ui.sandbox.place import WORKSPACE, Place
from src.ui.sandbox.setup import prepared


async def _call(work, *arguments):
    try:
        return await asyncio.to_thread(work, *arguments)
    except ValueError as error:
        raise BridgeError(400, str(error)) from None
    except OSError:
        raise BridgeError(503, "Unable to read or save the SSH connections.") from None


def _listing() -> dict:
    """`detected` ones come only from the person's SSH config, whose other hosts are in `hosts`. Blocking."""
    saved = forge_settings.load()
    names = {entry.name for entry in saved}
    found = [Connection(name, alias=alias) for name, alias in ssh_config.detected().items() if name not in names]
    return {"connections": [{**asdict(entry), "forge": entry.forge, "detected": entry in found} for entry in (*saved, *found)],
            "hosts": list(ssh_config.hosts())}


async def _answer(status: int = 200) -> Response:
    return JSONResponse({**await _call(_listing), "key": await _call(forge_settings.public_key)}, status_code=status)


async def _known_place(request: Request) -> Place:
    name = request.path_params["name"]
    if all(name != entry["name"] for entry in (await _call(_listing))["connections"]):
        raise BridgeError(404, "That connection is not in the list.")
    return Place(name, str(WORKSPACE))


async def _saved(request: Request) -> Connection:
    entry = await _call(forge_settings.find, request.path_params["name"])
    if entry is None:
        raise BridgeError(404, "That connection is not in the list.")
    return entry


async def _fields(request: Request, *named: str) -> dict:
    texts = {*named, "host", "user", "folder", "alias"}
    body = await json_body(request, {*texts, "port"})
    return {"port": body.get("port"), **{field: text_field(field, body.get(field)).strip() for field in texts}}


async def connections(request: Request) -> Response:
    return await _answer()


async def add(request: Request) -> Response:
    fields = await _fields(request, "name")
    await _call(partial(forge_settings.add, **fields))
    return await _answer(201)


async def change(request: Request) -> Response:
    entry, fields = await _saved(request), await _fields(request)
    await _call(partial(forge_settings.change, name=entry.name, **fields))
    return await _answer()


async def remove(request: Request) -> Response:
    """Only the entry here; the server and its files stay."""
    await _call(forge_settings.remove, (await _saved(request)).name)
    return await _answer()


async def forget_identity(request: Request) -> Response:
    await _call(forge_settings.forget_identity, await _saved(request))
    return Response(status_code=204)


async def check(request: Request) -> Response:
    """Only connects; changes nothing there."""
    answer, _ = await ask(await _known_place(request), "look")
    return JSONResponse({"claude": answer.get("claude"), "npm": answer.get("npm") is True})


async def set_up(request: Request) -> Response:
    """Connects, and installs Claude Code when the server has another version or none."""
    place = await _known_place(request)
    answer = await prepared(place, update=True)
    return JSONResponse({"claude": answer.get("claude")})


def sandbox_routes() -> list[BaseRoute]:
    return [
        Route("/sandboxes", connections),
        Route("/sandboxes", add, methods=["POST"]),
        Route("/sandboxes/{name}", change, methods=["PUT"]),
        Route("/sandboxes/{name}", remove, methods=["DELETE"]),
        Route("/sandboxes/{name}/identity", forget_identity, methods=["DELETE"]),
        Route("/sandboxes/{name}/check", check, methods=["POST"]),
        Route("/sandboxes/{name}/setup", set_up, methods=["POST"]),
    ]
