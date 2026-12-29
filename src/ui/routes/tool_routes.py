"""The skills and MCP servers a session can use."""
from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src import api_marketplace
from src.errors import BridgeError
from src.mcp_servers import health, marketplace, own_servers
from src.mcp_servers.catalog import add_own, fixed_ids, remove_own, set_enabled, states_with_descriptors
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


def known_ids() -> set[str]:
    return fixed_ids() | set(own_servers.load())


async def mcp_health(request: Request) -> Response:
    """Check one configured server over the trusted launch path; runs no tool and changes nothing."""
    body = await json_body(request, {"id"})
    server_id = body.get("id")
    if not isinstance(server_id, str) or not server_id or len(server_id) > 32:
        raise BridgeError(400, "id must be a server name.")
    if server_id not in await asyncio.to_thread(known_ids):
        raise BridgeError(404, "MCP server not found.")
    return JSONResponse(await health.check(server_id))


async def mcp_marketplace(request: Request) -> Response:
    q = request.query_params.get("q", "")
    category = request.query_params.get("category", "")
    try:
        return JSONResponse(await marketplace.browse(q, category))
    except (httpx.HTTPError, OSError, ValueError):
        raise BridgeError(503, "Could not load the MCP catalog from GitHub. Try again later.") from None


async def mcp_marketplace_refresh(request: Request) -> Response:
    try:
        await marketplace.refresh()
        return JSONResponse(await marketplace.browse())
    except (httpx.HTTPError, OSError, ValueError):
        raise BridgeError(503, "Could not refresh the MCP catalog from GitHub. Try again later.") from None


async def mcp_marketplace_connect(request: Request) -> Response:
    body = await json_body(request, {"repo"})
    repo = body.get("repo")
    if not isinstance(repo, str):
        raise BridgeError(400, "repo must be a string.")
    try:
        proposal = await marketplace.propose(repo, fixed_ids())
    except ValueError as error:
        raise BridgeError(400, str(error)) from None
    if proposal["complete"]:
        try:
            await asyncio.to_thread(add_own, proposal["name"], proposal["fields"])
        except (ValueError, OSError):
            pass  # the form still lets the user fix it
        else:
            return JSONResponse({"added": True, "servers": await states_with_descriptors(), "prefill": None})
    prefill = {key: proposal[key] for key in ("name", "repo", "repo_url", "fields")}
    return JSONResponse({"added": False, "servers": None, "prefill": prefill})


async def apis(request: Request) -> Response:
    q = request.query_params.get("q", "")
    category = request.query_params.get("category", "")
    auth = request.query_params.get("auth", "")
    try:
        return JSONResponse(await api_marketplace.browse(q, category, auth))
    except (httpx.HTTPError, OSError, ValueError):
        raise BridgeError(503, "Could not load the API catalog from GitHub. Try again later.") from None


async def apis_refresh(request: Request) -> Response:
    try:
        await api_marketplace.refresh()
        return JSONResponse(await api_marketplace.browse())
    except (httpx.HTTPError, OSError, ValueError):
        raise BridgeError(503, "Could not refresh the API catalog from GitHub. Try again later.") from None


def tool_routes() -> list[BaseRoute]:
    return [
        Route("/skills", skills),
        Route("/mcp", mcp_list),
        Route("/mcp", mcp_add, methods=["POST"]),
        Route("/mcp/health", mcp_health, methods=["POST"]),
        Route("/mcp/marketplace", mcp_marketplace),
        Route("/mcp/marketplace/refresh", mcp_marketplace_refresh, methods=["POST"]),
        Route("/mcp/marketplace/connect", mcp_marketplace_connect, methods=["POST"]),
        Route("/apis", apis),
        Route("/apis/refresh", apis_refresh, methods=["POST"]),
        Route("/mcp/{id}", mcp_switch, methods=["PUT"]),
        Route("/mcp/{id}", mcp_remove, methods=["DELETE"]),
        Route("/mcp/{id}/server", mcp_change, methods=["PUT"]),
    ]
