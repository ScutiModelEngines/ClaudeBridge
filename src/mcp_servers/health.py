"""Whether one configured MCP server answers, without running any of its tools.

Only built-in modules may start processes. Never run a user-supplied command.
A URL server is reached with the headers of its first account.

An unknown id, a disabled server or an unsupported transport never starts a process.
The check is bounded to five seconds and its transport is closed either way. Only a
state, a check time and a fixed reason code leave this module; no response, message
or credential does.
"""
from __future__ import annotations

import asyncio
import os
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.sse import sse_client
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from . import catalog, own_servers

TIMEOUT_SECONDS = 5.0

HEALTHY, FAILED, UNVERIFIED = "healthy", "failed", "unverified"

# Fixed codes the page turns into its own wording; never a message from the server.
REASONS = {
    "unavailable": "That server is not in the catalog.",
    "not-configured": "The server has no saved settings yet.",
    "disabled": "The server is switched off.",
    "not-set-up": "FreeRouter is not set up, so this server cannot run.",
    "no-command": "The server's command was not found.",
    "not-installed": "The server's launcher is not installed.",
    "unsupported-transport": "This kind of server cannot be checked.",
    "timed-out": "The server did not answer within five seconds.",
    "did-not-answer": "The server did not answer as an MCP server.",
}


async def check(server_id: str) -> dict:
    """The state, the check time and a fixed reason code for one configured server."""
    kind, name, entry, problem = await asyncio.to_thread(_resolve, server_id)
    checked = int(time.time())
    if problem is not None:
        state = FAILED if problem in ("not-installed", "not-set-up", "no-command") else UNVERIFIED
        return {"id": server_id, "state": state, "checked_at": checked, "reason": problem}
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            await _probe(kind, name, entry)
    except (TimeoutError, asyncio.TimeoutError):
        return _failed(server_id, checked, "timed-out")
    except Exception:
        return _failed(server_id, checked, "did-not-answer")
    return {"id": server_id, "state": HEALTHY, "checked_at": checked, "reason": None}


def _failed(server_id: str, checked: int, reason: str) -> dict:
    return {"id": server_id, "state": FAILED, "checked_at": checked, "reason": reason}


async def _probe(kind: str, name: str, entry: dict) -> None:
    if kind == "command":
        return await _command(name, entry)
    if kind in ("http", "sse"):
        return await _url(kind, name, entry)
    raise ValueError("unsupported transport")


async def _command(name: str, entry: dict) -> None:
    parameters = StdioServerParameters(command=sys.executable, args=entry["args"],
                                       env={"PYTHONPATH": str(catalog.ROOT), "BRIDGE_AUTH_DIR": str(catalog.bridge_dir())})
    with open(os.devnull, "w") as sink:
        async with stdio_client(parameters, errlog=sink) as streams:
            await _handshake(streams)


async def _url(kind: str, name: str, entry: dict) -> None:
    import httpx2

    headers = await _secrets(entry)
    timeout = httpx2.Timeout(TIMEOUT_SECONDS)
    async with httpx2.AsyncClient(headers=headers, timeout=timeout) as client:
        opener = (sse_client(entry["url"], headers=headers, timeout=TIMEOUT_SECONDS) if kind == "sse"
                  else streamable_http_client(entry["url"], http_client=client))
        async with opener as streams:
            await _handshake(streams)


async def _handshake(streams) -> None:
    read, write = streams
    async with ClientSession(read, write, read_timeout_seconds=TIMEOUT_SECONDS) as session:
        await session.initialize()
        await session.list_tools()


async def _secrets(entry: dict) -> dict[str, str]:
    """The first account's opened values. Round-robin is not consulted, so nothing rotates."""
    return await asyncio.to_thread(own_servers.opened_secrets, entry)


def _resolve(server_id: str) -> tuple[str, str, dict, str | None]:
    """The kind, name, launch entry and a problem code; a problem never probes."""
    row = next((each for each in catalog.states() if each["id"] == server_id), None)
    if row is None:
        return "", "", {}, "unavailable"
    if not row["enabled"]:
        return "", "", {}, "disabled"
    if row["group"] == "built-in":
        if not row["ready"]:
            return "", "", {}, "not-set-up"
        return "command", server_id, _builtin(server_id), None
    if row["group"] == "preset":
        return "", "", {}, "unsupported-transport"
    entry = own_servers.load().get(server_id)
    if entry is None:
        return "", "", {}, "not-configured"
    kind = entry.get("kind", "")
    if kind not in ("http", "sse"):
        return kind, server_id, entry, "unsupported-transport"
    return kind, server_id, entry, None


def _builtin(server_id: str) -> dict:
    server = next(each for each in catalog.SERVERS if each.id == server_id)
    return {"kind": "command", "command": sys.executable, "args": ["-m", server.module]}
