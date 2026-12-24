"""One call to FreeRouter, which picks the model and fails over between its providers.

RouterError messages hold short reasons and FreeRouter's own error sentence only -- never keys, headers or answers.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from inspect import isawaitable
from typing import Any

import httpx

from src.mcp_servers.router_settings import Router, load

_MAX_REASON = 300


class RouterError(Exception):
    """The call failed; the message is safe to show."""


def require_router() -> Router:
    """FreeRouter as saved, or an error that tells the user to run setup."""
    router = load()
    if router is None:
        raise RouterError("FreeRouter is not set up. Add it under Connections or run setup.bat routers.")
    return router


def _refusal(response: httpx.Response) -> str:
    if response.status_code == 404:
        return "FreeRouter does not have this call yet. Update FreeRouter."
    try:
        said = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        said = None
    return f"FreeRouter: {said[:_MAX_REASON]}" if isinstance(said, str) and said else f"FreeRouter: HTTP {response.status_code}"


async def call(router: Router, path: str, parse: Callable[[httpx.Response], Any], *, timeout: float,
               transport: httpx.AsyncBaseTransport | None = None, **body: Any) -> Any:
    """POST `body` (httpx's json, data and files) and return what `parse` makes of the answer; it may be async, and
    gives None for an unusable answer. The timeout covers parsing too."""
    try:
        async with asyncio.timeout(timeout), httpx.AsyncClient(
                transport=transport, trust_env=False, follow_redirects=False, timeout=None) as client:
            response = await client.post(router.url + path, headers={"Authorization": f"Bearer {router.key}"}, **body)
            if not response.is_success:
                raise RouterError(_refusal(response))
            value = parse(response)
            if isawaitable(value):
                value = await value
    except TimeoutError:
        raise RouterError("FreeRouter: timeout") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise RouterError("FreeRouter: connection error") from None
    except (ValueError, KeyError, TypeError):
        raise RouterError("FreeRouter: unreadable reply") from None
    if value is None:
        raise RouterError("FreeRouter: unusable reply")
    return value
