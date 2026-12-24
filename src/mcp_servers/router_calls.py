"""One call across the routers, with fallback.

RouterError messages name routers and short reasons only -- never keys,
headers or response bodies.
"""
from __future__ import annotations

import asyncio
import time
from inspect import isawaitable

import httpx

from src.mcp_servers.router_settings import Router, load

_MODEL_TRIES = 3


class RouterError(Exception):
    """Every router failed; the message names routers and short reasons only."""


class _Failed(Exception):
    """This try failed, for the short reason in the message; the next one may work."""


def require_routers() -> list[Router]:
    """Load the configured routers, or raise telling the user to run setup."""
    routers = load()
    if not routers:
        raise RouterError("No routers are configured. Run setup.bat routers to add one.")
    return routers


def _auth(router: Router) -> dict[str, str]:
    return {"Authorization": f"Bearer {router.key}"}


async def _listed_models(client: httpx.AsyncClient, router: Router, kind: str, subtype: str | None,
                         deadline: float) -> list[str]:
    try:
        async with asyncio.timeout(deadline - time.monotonic()):
            response = await client.get(router.url + "/v1/models", headers=_auth(router))
            if not response.is_success:
                raise _Failed(f"model catalogue HTTP {response.status_code}")
            entries = response.json()["data"]
            if not isinstance(entries, list):
                raise TypeError
            # One model per provider: one provider out of credit must not use up every try.
            by_provider: dict[str, str] = {}
            for entry in entries:
                if (isinstance(entry, dict) and entry.get("type") == kind
                        and (subtype is None or entry.get("subtype") == subtype)):
                    model_id = entry.get("id")
                    if isinstance(model_id, str) and model_id:
                        by_provider.setdefault(model_id.split("/")[0], model_id)
            if time.monotonic() >= deadline:
                raise TimeoutError
    except (TimeoutError, httpx.TimeoutException):
        raise _Failed("model catalogue timeout") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise _Failed("model catalogue connection error") from None
    except (ValueError, KeyError, TypeError):
        raise _Failed("unreadable model catalogue") from None
    if not by_provider:
        raise _Failed("no matching model")
    return list(by_provider.values())[:_MODEL_TRIES]


async def _ask(client: httpx.AsyncClient, router: Router, model: str, build, parse, seconds: float) -> object:
    """One request. Raises TimeoutError, or _Failed when the next try may work."""
    deadline = time.monotonic() + seconds
    try:
        async with asyncio.timeout(seconds):
            kwargs = dict(build(router, model))
            method = kwargs.pop("method")
            path = kwargs.pop("path")
            headers = httpx.Headers(kwargs.get("headers"))
            headers.update(_auth(router))
            kwargs.update(headers=headers, follow_redirects=False)
            if time.monotonic() >= deadline:
                raise TimeoutError
            response = await client.request(method, router.url + path, **kwargs)
            if not response.is_success:
                raise _Failed(f"HTTP {response.status_code}")
            value = parse(router, response)
            if isawaitable(value):
                value = await value
            if time.monotonic() >= deadline:
                raise TimeoutError
    except (TimeoutError, httpx.TimeoutException):
        raise TimeoutError from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise _Failed("connection error") from None
    except (ValueError, KeyError, TypeError, RouterError):
        raise _Failed("unreadable reply") from None
    if value is None:
        raise _Failed("unusable reply")
    return value


async def call(
    routers: list[Router],
    build,
    parse,
    *,
    timeout: float,
    model: str = "",
    kind: str | None = None,
    subtype: str | None = None,
    retry_after_timeout: bool = True,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[Router, object]:
    """Try each router's candidate models in order until one yields a value.

    build(router, model) returns request kwargs with "method" and "path";
    an empty model tells it to omit the model. parse(router, response) may
    return an awaitable. The timeout includes discovery, requests and parsing.
    """
    if not routers:
        raise RouterError("no routers to call")
    deadline = time.monotonic() + timeout
    reasons: list[str] = []
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=None
    ) as client:
        for index, router in enumerate(routers):
            now = time.monotonic()
            # A call that may not be retried after a timeout gets all the time left: splitting it would only cut off
            # a slow generation. Otherwise each router, then each model, gets an equal share.
            share = (deadline - now) / (len(routers) - index if retry_after_timeout else 1)
            if share <= 0:
                reasons.append("timeout")
                break
            router_deadline = now + share
            candidates = [model]
            if not model and router.name == "omniroute" and kind is not None:
                try:
                    candidates = await _listed_models(client, router, kind, subtype, router_deadline)
                except _Failed as failure:
                    reasons.append(f"{router.name}: {failure}")
                    continue
            for tried, candidate in enumerate(candidates):
                left = router_deadline - time.monotonic()
                try:
                    if left <= 0:
                        raise TimeoutError
                    return router, await _ask(client, router, candidate, build, parse,
                                              left / (len(candidates) - tried if retry_after_timeout else 1))
                except TimeoutError:
                    if not retry_after_timeout:
                        raise RouterError(f"call failed: {router.name}: timeout") from None
                    reasons.append(f"{router.name}: timeout")
                    if left <= 0:
                        break
                except _Failed as failure:
                    reasons.append(f"{router.name}: {failure}")
    raise RouterError(f"call failed: {'; '.join(reasons)}")
