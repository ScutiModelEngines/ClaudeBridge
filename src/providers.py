"""API key providers: the table in providers.json and their keys in routers.json.

providers.json lives at the project root and maps an id to
{name, url, auth, models_url, ask_guard, window, opus, sonnet, haiku, fable}.
A provider's settings join the routers in routers.json: its url, tier ids, window
and a key stored as the output of PowerShell ConvertFrom-SecureString — the hex
of a Windows DPAPI blob (current user) whose plaintext is UTF-16LE, so PowerShell
reads back what we write and we read back what PowerShell writes. A key is never
logged or printed. Every function is blocking; the web UI moves them to a thread.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import tempfile
from ctypes import wintypes

from src.mcp_servers.router_settings import bridge_dir
from src.tiers import ROOT

_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9-]*$")  # as tools/providers.ps1 filters
_PROVIDER_AUTH = {"token", "api_key", "bridge"}


def api_providers() -> dict[str, dict]:
    """The providers.json table in file order; {} when missing or broken.

    An entry is a dict with a string name, a valid id and a known auth; the same rows tools/providers.ps1 returns."""
    try:
        table = json.loads((ROOT / "providers.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(table, dict):
        return {}
    return {provider_id: entry for provider_id, entry in table.items()
            if isinstance(provider_id, str) and _PROVIDER_ID.fullmatch(provider_id)
            and isinstance(entry, dict) and isinstance(entry.get("name"), str)
            and entry.get("auth") in _PROVIDER_AUTH}


try:  # CryptProtectData and CryptUnprotectData are Windows-only.
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
except OSError:
    _crypt32 = None
    _kernel32 = None


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _decrypt_key(hex_blob: str) -> str | None:
    """Decrypt a DPAPI-protected key; None when it cannot be decrypted."""
    if _crypt32 is None:
        return None
    try:
        data = bytes.fromhex(hex_blob)
    except ValueError:
        return None
    blob_in = _DataBlob(len(data), (ctypes.c_byte * len(data)).from_buffer_copy(data))
    blob_out = _DataBlob()
    if not _crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        return None
    try:
        if blob_out.cbData == 0 or not blob_out.pbData:
            return None
        plain = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if _kernel32 is not None:
            _kernel32.LocalFree(blob_out.pbData)
    try:
        return plain.decode("utf-16-le")
    except UnicodeDecodeError:
        return None


def _protect_key(text: str) -> str | None:
    """CryptProtectData (current user) of UTF-16LE text as hex, the format
    ConvertTo-SecureString reads back and ConvertFrom-SecureString writes. None on failure."""
    if _crypt32 is None:
        return None
    data = text.encode("utf-16-le")
    blob_in = _DataBlob(len(data), (ctypes.c_byte * len(data)).from_buffer_copy(data))
    blob_out = _DataBlob()
    if not _crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        return None
    try:
        if blob_out.cbData == 0 or not blob_out.pbData:
            return None
        return bytes(ctypes.string_at(blob_out.pbData, blob_out.cbData)).hex()
    finally:
        if _kernel32 is not None:
            _kernel32.LocalFree(blob_out.pbData)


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
    return _decrypt_key(key) if isinstance(key, str) and key else None


def save(provider_id: str, *, url: str, key: str | None, tiers: dict[str, str],
         window: int | None) -> None:
    """Write the provider's routers.json entry atomically, keeping the other entries.

    With no key given, the saved key stays only when the url is unchanged; a
    changed url raises ValueError, asking for a new key. A given key is plain
    text and is protected with DPAPI first; an unprotectable key raises OSError.
    """
    entry = saved(provider_id)
    if key is None:
        key = entry.get("key")
        if key and entry.get("url") != url:
            raise ValueError("A changed URL needs a new key.")
    else:
        protected = _protect_key(key)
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
    _write_routers(data)


def delete(provider_id: str) -> None:
    """Drop the provider's entry from routers.json atomically; no-op when it has none."""
    data = _routers()
    if provider_id not in data:
        return
    del data[provider_id]
    _write_routers(data)


def _write_routers(data: dict) -> None:
    """Write routers.json as temp file plus replace, like Save-Router in routers.ps1."""
    path = bridge_dir() / "routers.json"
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
