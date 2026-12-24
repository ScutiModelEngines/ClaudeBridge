"""Calls the FreeRouter service with the saved client key."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx

from src.errors import BridgeError
from src.mcp_servers.router_settings import Router, load

PROVIDER = "freemodels"


def _saved_router() -> Router:
    """Blocking."""
    found = load(names=(PROVIDER,))
    if not found:
        raise BridgeError(503, "FreeRouter is not set up. Save its address and client key under Connections > FreeRouter.",
                          final=True)
    return found[0]


def refused() -> BridgeError:
    # Not 401: Claude Code would ask the person to log in to Claude.
    return BridgeError(502, "FreeRouter refused the client key. Create one on its Keys page and save it under"
                            " Connections > FreeRouter.", final=True)


class FreeRouterClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def post(self, path: str, body: bytes, headers: dict[str, str]) -> httpx.Response:
        """The answer, not read yet: the caller closes it."""
        router = await asyncio.to_thread(_saved_router)
        return await self._send(self._http.build_request(
            "POST", router.url + path, content=body, headers={**headers, "authorization": f"Bearer {router.key}"}), stream=True)

    async def get(self, path: str, timeout: httpx.Timeout, params: dict[str, str] | None = None) -> Any:
        router = await asyncio.to_thread(_saved_router)
        answer = await self._send(self._http.build_request(
            "GET", router.url + path, params=params, headers={"authorization": f"Bearer {router.key}"}, timeout=timeout))
        if answer.status_code in (401, 403):
            raise refused()
        try:
            if answer.status_code != 200:
                raise ValueError
            return answer.json()
        except ValueError:
            raise BridgeError(502, f"FreeRouter answered HTTP {answer.status_code}.") from None

    async def _send(self, request: httpx.Request, *, stream: bool = False) -> httpx.Response:
        try:
            return await self._http.send(request, stream=stream)
        except httpx.HTTPError:
            # Not final: Claude Code tries again, which bridges a restart of the service.
            raise BridgeError(502, f"FreeRouter does not answer at {request.url.host}:{request.url.port or 80}.") from None
