"""Where Forge is, the sandboxes the user added, and the SSH key ClaudeBridge uses for them. Blocking."""
from __future__ import annotations

import os
import re
from pathlib import Path
from threading import Lock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from src.bridge_folder import bridge_dir
from src.ui.sandbox.place import SANDBOX_NAME
from src.ui.store import _read, _write

DEFAULT_PORT = 29410
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,252}[A-Za-z0-9])?")
_lock = Lock()


def key_path() -> Path:
    return bridge_dir() / "forge_key"


def known_hosts_path() -> Path:
    return bridge_dir() / "forge_known_hosts"


def _settings_path() -> Path:
    return bridge_dir() / "forge.json"


def load() -> dict:
    saved = _read(_settings_path(), {})
    host, port, names = saved.get("host"), saved.get("port"), saved.get("sandboxes")
    return {"host": host if isinstance(host, str) and _HOST.fullmatch(host) else "",
            "port": port if type(port) is int and 0 < port < 65536 else DEFAULT_PORT,
            "sandboxes": [name for name in names if isinstance(name, str) and SANDBOX_NAME.fullmatch(name)]
            if isinstance(names, list) else []}


def add(host: str, port: int, sandbox: str) -> dict:
    """ValueError with a message for the person when a value cannot be used."""
    if not _HOST.fullmatch(host):
        raise ValueError("Enter the server's name or address without http://, for example myserver.local.")
    if type(port) is not int or not 0 < port < 65536:
        raise ValueError("Enter a port from 1 to 65535.")
    if not SANDBOX_NAME.fullmatch(sandbox):
        raise ValueError("Enter the sandbox name as Forge shows it.")
    with _lock:
        current = load()
        names = list(dict.fromkeys([*current["sandboxes"], sandbox]))
        _write(_settings_path(), {"host": host, "port": port, "sandboxes": names})
    return load()


def remove(sandbox: str) -> dict:
    with _lock:
        current = load()
        _write(_settings_path(), {**current, "sandboxes": [name for name in current["sandboxes"] if name != sandbox]})
    return load()


def public_key() -> str:
    """The key to add in Forge. The pair is made once."""
    public = key_path().with_suffix(".pub")
    with _lock:
        if not key_path().exists() or not public.exists():
            _make_key(public)
        return public.read_text(encoding="ascii").strip()


def _make_key(public: Path) -> None:
    key = Ed25519PrivateKey.generate()
    key_path().parent.mkdir(parents=True, exist_ok=True)
    key_path().unlink(missing_ok=True)
    handle = os.open(key_path(), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(handle, "wb") as file:
        file.write(key.private_bytes(Encoding.PEM, PrivateFormat.OpenSSH, NoEncryption()))
    line = key.public_key().public_bytes(Encoding.OpenSSH, PublicFormat.OpenSSH)
    public.write_bytes(line + b" claude-bridge\n")
