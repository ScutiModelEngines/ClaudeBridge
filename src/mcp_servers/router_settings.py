"""Router settings saved by tools/routers.ps1.

routers.json lives at the default path below and is an
object with keys ``omniroute`` and ``freellmapi`` (plus ``opencode``, ``freeclaudecode``, ``openllm`` and ``ninerouter`` for FreeModels), each with ``url`` and
``key``. ``key`` is the output of PowerShell ``ConvertFrom-SecureString``: a
hex string of a Windows DPAPI blob (current user) whose plaintext is UTF-16LE.

Keys are decrypted with ``CryptUnprotectData`` via ctypes and are never logged
or printed.
"""
from __future__ import annotations

import ctypes
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from ctypes import wintypes


def bridge_dir() -> Path:
    """The bridge's per-user folder, the same one the web UI reads."""
    return Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-bridge")


ROUTERS: tuple[str, ...] = ("omniroute", "freellmapi")
# FreeModels also reads these sources: the MCP servers never use them. OpenCode's API is text-only;
# FreeClaudeCode is the ../FreeClaudeCodeService proxy; OpenLLM is the hosted openllm.sh gateway.
SOURCES: tuple[str, ...] = (*ROUTERS, "opencode", "freeclaudecode", "openllm", "ninerouter")

try:  # CryptUnprotectData is Windows-only; on other platforms decryption just fails.
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
except OSError:
    _crypt32 = None
    _kernel32 = None


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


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


def _decrypt_key(hex_blob: str) -> str | None:
    """Decrypt a DPAPI-protected key blob; None when it cannot be decrypted."""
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
        key = _decrypt_key(str(entry.get("key") or "")) if entry.get("key") else None
        if not url or not key:
            continue
        routers.append(Router(name=name, url=url, key=key))
    return routers
