"""Router settings saved by tools/routers.ps1.

routers.json is an object with keys ``omniroute`` and ``freellmapi`` (plus ``freemodels`` for FreeRouter), each with
``url`` and ``key``. The key is protected with DPAPI (src/dpapi.py).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from src.dpapi import unprotect


def bridge_dir() -> Path:
    """The bridge's per-user folder, the same one the web UI reads."""
    return Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-bridge")


ROUTERS: tuple[str, ...] = ("omniroute", "freellmapi")


@dataclass(frozen=True)
class Router:
    name: str
    url: str
    key: str = field(repr=False)


def _read(path: Path) -> object:
    """Read routers.json as utf-8-sig; anything unreadable counts as empty."""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _normalise_url(value: str) -> str | None:
    """Only http/https with a host and no credentials, query or fragment.

    Strips a trailing "/" and "/v1". Returns None for anything else.
    """
    try:
        parsed = urlparse(value.strip())
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    url = parsed.geturl().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


def configured(path: Path | None = None) -> tuple[str, ...]:
    """Router names that have a url and a saved key, in ROUTERS order. No decrypting."""
    saved = _read(path or bridge_dir() / "routers.json")
    if not isinstance(saved, dict):
        return ()
    result: list[str] = []
    for name in ROUTERS:
        entry = saved.get(name)
        if isinstance(entry, dict) and entry.get("url") and entry.get("key"):
            result.append(name)
    return tuple(result)


def load(path: Path | None = None, names: tuple[str, ...] = ROUTERS) -> list[Router]:
    """Routers in `names` order with decrypted keys.

    A router whose url is invalid or whose key cannot be decrypted is left out.
    """
    saved = _read(path or bridge_dir() / "routers.json")
    if not isinstance(saved, dict):
        return []
    routers: list[Router] = []
    for name in names:
        entry = saved.get(name)
        if not isinstance(entry, dict):
            continue
        url = _normalise_url(str(entry.get("url") or ""))
        key = unprotect(str(entry.get("key") or "")) if entry.get("key") else None
        if not url or not key:
            continue
        routers.append(Router(name=name, url=url, key=key))
    return routers
