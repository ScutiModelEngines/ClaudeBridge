"""What the user saved for an API key provider: its entry in routers.json, beside the routers.

An entry holds the url, tier ids, window and the key, protected by src/protected_keys.py. Every function is blocking; the web UI
moves them to a thread.
"""
from __future__ import annotations

import json
import os
import tempfile

from src.mcp_servers.router_settings import bridge_dir
from src.protected_keys import protect, unprotect


def _routers() -> dict:
    """The whole routers.json; anything unreadable or not an object counts as empty."""
    try:
        data = json.loads((bridge_dir() / "routers.json").read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def saved(provider_id: str) -> dict:
    """The provider's routers.json entry, key still encrypted; {} when it has none."""
    entry = _routers().get(provider_id)
    return entry if isinstance(entry, dict) else {}


def load_key(provider_id: str) -> str | None:
    """The decrypted key of a provider; None when it has none or it cannot be decrypted."""
    key = saved(provider_id).get("key")
    return unprotect(key) if isinstance(key, str) and key else None


def save(provider_id: str, *, url: str, key: str | None, tiers: dict[str, str],
         window: int | None) -> None:
    """Write the provider's routers.json entry atomically, keeping the other entries.

    With no key given, the saved key stays only when the url is unchanged; a
    changed url raises ValueError, asking for a new key. A given key is plain
    text and is protected first; an unprotectable key raises OSError.
    """
    entry = saved(provider_id)
    if key is None:
        key = entry.get("key")
        if key and entry.get("url") != url:
            raise ValueError("A changed URL needs a new key.")
    else:
        protected = protect(key)
        if protected is None:
            raise OSError("The API key could not be protected.")
        key = protected
    new_entry: dict = {"url": url}
    if key:
        new_entry["key"] = key
    new_entry.update(tiers)
    if window is not None:
        new_entry["window"] = window
    data = _routers()
    data[provider_id] = new_entry
    write_json("routers.json", data)


def delete(provider_id: str) -> None:
    """Drop the provider's entry from routers.json atomically; no-op when it has none."""
    data = _routers()
    if provider_id not in data:
        return
    del data[provider_id]
    write_json("routers.json", data)


def write_json(name: str, data: dict) -> None:
    """Write a file of the bridge folder as temp file plus replace, like Save-Router in routers.ps1."""
    path = bridge_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
