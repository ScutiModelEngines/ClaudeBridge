"""The skills and MCP servers a session can use."""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.mcp_servers.catalog import set_enabled, states_with_descriptors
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


def tool_routes() -> list[BaseRoute]:
    return [
        Route("/skills", skills),
        Route("/mcp", mcp_list),
        Route("/mcp/{id}", mcp_switch, methods=["PUT"]),
    ]
