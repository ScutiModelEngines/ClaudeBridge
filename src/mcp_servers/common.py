"""Shared router-call helpers for the MCP servers.

RouterError messages name routers and short reasons only -- never keys,
headers or response bodies.
"""
from __future__ import annotations

import asyncio
import base64
import secrets
import time
from datetime import datetime
from inspect import isawaitable
from pathlib import Path
from urllib.parse import urlparse

import httpx

from src.mcp_servers.router_settings import Router, bridge_dir, load


class RouterError(Exception):
    """Every router failed; the message names routers and short reasons only."""


def require_routers() -> list[Router]:
    """Load the configured routers, or raise telling the user to run setup."""
    routers = load()
    if not routers:
        raise RouterError("No routers are configured. Run setup.bat routers to add one.")
    return routers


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
            auth = {"Authorization": f"Bearer {router.key}"}
            candidates = [model]
            if not model and router.name == "omniroute" and kind is not None:
                try:
                    async with asyncio.timeout(router_deadline - time.monotonic()):
                        response = await client.get(router.url + "/v1/models", headers=auth)
                        if not response.is_success:
                            reasons.append(f"{router.name}: model catalogue HTTP {response.status_code}")
                            continue
                        entries = response.json()["data"]
                        if not isinstance(entries, list):
                            raise TypeError
                        candidates = []
                        providers: set[str] = set()
                        for entry in entries:
                            if (
                                isinstance(entry, dict)
                                and entry.get("type") == kind
                                and (subtype is None or entry.get("subtype") == subtype)
                            ):
                                model_id = entry.get("id")
                                # One model per provider: one provider out of credit must not use up every try.
                                if isinstance(model_id, str) and model_id and model_id.split("/")[0] not in providers:
                                    providers.add(model_id.split("/")[0])
                                    candidates.append(model_id)
                                    if len(candidates) == 3:
                                        break
                        if time.monotonic() >= router_deadline:
                            raise TimeoutError
                except (TimeoutError, httpx.TimeoutException):
                    reasons.append(f"{router.name}: model catalogue timeout")
                    continue
                except (httpx.HTTPError, httpx.InvalidURL):
                    reasons.append(f"{router.name}: model catalogue connection error")
                    continue
                except (ValueError, KeyError, TypeError):
                    reasons.append(f"{router.name}: unreadable model catalogue")
                    continue
                if not candidates:
                    reasons.append(f"{router.name}: no matching model")
                    continue

            for candidate_index, candidate in enumerate(candidates):
                now = time.monotonic()
                if now >= router_deadline:
                    if not retry_after_timeout:
                        raise RouterError(f"call failed: {router.name}: timeout")
                    reasons.append(f"{router.name}: timeout")
                    break
                attempt_share = (router_deadline - now) / (len(candidates) - candidate_index if retry_after_timeout else 1)
                attempt_deadline = now + attempt_share
                try:
                    async with asyncio.timeout(attempt_share):
                        kwargs = dict(build(router, candidate))
                        method = kwargs.pop("method")
                        path = kwargs.pop("path")
                        headers = httpx.Headers(kwargs.get("headers"))
                        headers.update(auth)
                        kwargs.update(headers=headers, follow_redirects=False)
                        if time.monotonic() >= attempt_deadline:
                            raise TimeoutError
                        response = await client.request(method, router.url + path, **kwargs)
                        if not response.is_success:
                            reasons.append(f"{router.name}: HTTP {response.status_code}")
                            continue
                        value = parse(router, response)
                        if isawaitable(value):
                            value = await value
                        if time.monotonic() >= attempt_deadline:
                            raise TimeoutError
                except (TimeoutError, httpx.TimeoutException):
                    if not retry_after_timeout:
                        raise RouterError(f"call failed: {router.name}: timeout") from None
                    reasons.append(f"{router.name}: timeout")
                    continue
                except (httpx.HTTPError, httpx.InvalidURL):
                    reasons.append(f"{router.name}: connection error")
                    continue
                except (ValueError, KeyError, TypeError, RouterError):
                    reasons.append(f"{router.name}: unreadable reply")
                    continue
                if value is None:
                    reasons.append(f"{router.name}: unusable reply")
                    continue
                return router, value
    detail = "; ".join(reasons) if reasons else "all routers failed"
    raise RouterError(f"call failed: {detail}")


def media_dir() -> Path:
    """The bridge media folder, created when first needed."""
    directory = bridge_dir() / "media"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def save_media(data: bytes, suffix: str) -> Path:
    """Save data to a uniquely named file in media_dir and return its path."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"{stamp}-{secrets.token_hex(4)}{suffix}"
    path = media_dir() / name
    path.write_bytes(data)
    return path


async def fetch_media(
    router: Router,
    url: str,
    *,
    max_bytes: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    """Fetch media from a base64 data: URL or an http/https URL.

    The router key is sent only when the URL matches the router's scheme,
    host and port. No redirects are followed. Reading stops at max_bytes and
    RouterError is raised for anything that cannot be returned.
    """
    if url.startswith("data:"):
        return _decode_data_url(url)
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise RouterError("fetch_media: unsupported URL")
    router_parsed = urlparse(router.url)
    headers: dict[str, str] = {}
    if (
        parsed.scheme == router_parsed.scheme
        and parsed.hostname == router_parsed.hostname
        and parsed.port == router_parsed.port
    ):
        headers["Authorization"] = f"Bearer {router.key}"
    try:
        async with httpx.AsyncClient(
            transport=transport, trust_env=False, follow_redirects=False, timeout=None
        ) as client:
            async with client.stream("GET", url, headers=headers) as response:
                if not response.is_success:
                    raise RouterError(f"fetch_media: HTTP {response.status_code}")
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    chunks.append(chunk)
                    total += len(chunk)
                    if total > max_bytes:
                        raise RouterError("fetch_media: body too large")
                return b"".join(chunks)
    except httpx.HTTPError as exc:
        if isinstance(exc, RouterError):
            raise
        raise RouterError("fetch_media: connection error") from exc


def _decode_data_url(url: str) -> bytes:
    """Decode a data: URL (base64 or plain) into bytes."""
    _, sep, data = url.partition(",")
    if not sep:
        raise RouterError("fetch_media: bad data: URL")
    if "base64" in url[: url.find(",")]:
        try:
            return base64.b64decode(data, validate=True)
        except ValueError:
            raise RouterError("fetch_media: bad base64 data")
    from urllib.parse import unquote_to_bytes

    return unquote_to_bytes(data)
