"""The skills and MCP servers a session can use."""
from __future__ import annotations

import asyncio
from collections.abc import Callable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.mcp_servers import own_servers
from src.mcp_servers.catalog import add_own, remove_own, set_enabled, states_with_descriptors
from src.ui.request_fields import json_body
from src.ui.sandbox.place import is_sandbox
from src.ui.skills import discover_skills


async def skills(request: Request) -> Response:
    cwd = request.query_params.get("cwd") or None
    if cwd and is_sandbox(cwd):
        return JSONResponse([])  # the skills of this computer are not in the sandbox
    return JSONResponse(await asyncio.to_thread(discover_skills, cwd))


async def mcp_list(request: Request) -> Response:
    servers = await states_with_descriptors()
    return JSONResponse({"servers": servers})


async def mcp_switch(request: Request) -> Response:
    body = await json_body(request, {"enabled"})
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


async def _saved(change: Callable[..., None], *values: object) -> Response:
    try:
        await asyncio.to_thread(change, *values)
    except KeyError:
        raise BridgeError(404, "MCP server not found.") from None
    except ValueError as error:
        raise BridgeError(400, str(error)) from None
    except OSError:
        raise BridgeError(503, "Unable to save the MCP server.") from None
    return JSONResponse({"servers": await states_with_descriptors()})


async def mcp_add(request: Request) -> Response:
    fields = await json_body(request, own_servers.FIELDS | {"name"})
    return await _saved(add_own, fields.pop("name", None), fields)


async def mcp_change(request: Request) -> Response:
    return await _saved(own_servers.change, request.path_params["id"], await json_body(request, own_servers.FIELDS))


async def mcp_remove(request: Request) -> Response:
    return await _saved(remove_own, request.path_params["id"])


def tool_routes() -> list[BaseRoute]:
    return [
        Route("/skills", skills),
        Route("/mcp", mcp_list),
        Route("/mcp", mcp_add, methods=["POST"]),
        Route("/mcp/{id}", mcp_switch, methods=["PUT"]),
        Route("/mcp/{id}", mcp_remove, methods=["DELETE"]),
        Route("/mcp/{id}/server", mcp_change, methods=["PUT"]),
    ]
