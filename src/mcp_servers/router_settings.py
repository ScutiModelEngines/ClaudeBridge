"""FreeRouter's address and key, from the routers.json that Connections and `setup.bat routers` save.

The key is protected with DPAPI (src/dpapi.py).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from src.dpapi import unprotect

_ENTRY = "freemodels"  # FreeRouter's former name


def bridge_dir() -> Path:
    """The bridge's per-user folder, the same one the web UI reads."""
    return Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-bridge")


@dataclass(frozen=True)
class Router:
    url: str
    key: str = field(repr=False)


def _entry(path: Path | None) -> dict:
    """The saved entry; anything unreadable counts as empty."""
    try:
        saved = json.loads((path or bridge_dir() / "routers.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    entry = saved.get(_ENTRY) if isinstance(saved, dict) else None
    return entry if isinstance(entry, dict) else {}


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


def configured(path: Path | None = None) -> bool:
    """Whether an address and a key are saved. No decrypting."""
    entry = _entry(path)
    return bool(entry.get("url") and entry.get("key"))


def load(path: Path | None = None) -> Router | None:
    """FreeRouter with its decrypted key; None when the address is invalid or the key cannot be decrypted."""
    entry = _entry(path)
    url = _normalise_url(str(entry.get("url") or ""))
    key = unprotect(str(entry.get("key") or "")) if entry.get("key") else None
    return Router(url=url, key=key) if url and key else None
