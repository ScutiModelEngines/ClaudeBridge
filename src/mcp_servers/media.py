"""Media a tool makes: fetched from the router, saved in the bridge's media folder."""
from __future__ import annotations

import base64
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlparse

import httpx

from src.mcp_servers.router_calls import RouterError
from src.mcp_servers.router_settings import Router, bridge_dir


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
    return unquote_to_bytes(data)
