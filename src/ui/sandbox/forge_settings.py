"""The SSH connections the user added (Forge sandboxes and other servers) and the key ClaudeBridge uses for them. Blocking."""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from threading import Lock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

from src.bridge_folder import bridge_dir
from src.ui.sandbox.place import SANDBOX_NAME, WORKSPACE, is_sandbox, parse
from src.ui.store import _read, _write

DEFAULT_PORT = 29410
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.:-]{0,252}[A-Za-z0-9])?")
_USER = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}")
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_FOLDER = re.compile(r"/[^/\0-\x1f][^\0-\x1f]{0,400}")
_lock = Lock()


@dataclass(frozen=True)
class Connection:
    """With `alias`, the person's own SSH config says the server, port, user and key."""
    name: str
    host: str = ""
    port: int = DEFAULT_PORT
    user: str = ""
    folder: str = str(WORKSPACE)
    alias: str = ""

    @property
    def forge(self) -> bool:
        return self.folder == str(WORKSPACE) and self.user in ("", self.name)


def key_path() -> Path:
    return bridge_dir() / "forge_key"


def known_hosts_path() -> Path:
    return bridge_dir() / "forge_known_hosts"


def _settings_path() -> Path:
    return bridge_dir() / "forge.json"


def _checked(name: object, host: object = "", port: object = DEFAULT_PORT, user: object = "",
             folder: object = str(WORKSPACE), alias: object = "") -> Connection:
    """ValueError with a message for the person when a value cannot be used."""
    if not isinstance(name, str) or not SANDBOX_NAME.fullmatch(name):
        raise ValueError("Use a name of 2 to 31 small letters, digits and dashes that starts with a letter.")
    if not isinstance(folder, str) or not _FOLDER.fullmatch(folder) or ".." in PurePosixPath(folder).parts:
        raise ValueError("Enter the whole path of the project folder, for example /home/me/projects.")
    folder = str(PurePosixPath(folder))
    if alias:
        if not isinstance(alias, str) or not _ALIAS.fullmatch(alias):
            raise ValueError("That entry of the SSH config cannot be used.")
        return Connection(name, folder=folder, alias=alias)
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        raise ValueError("Enter the server's name or address without http://, for example myserver.local.")
    if type(port) is not int or not 0 < port < 65536:
        raise ValueError("Enter a port from 1 to 65535.")
    if not isinstance(user, str) or not _USER.fullmatch(user):
        raise ValueError("Enter the user name you sign in with on the server.")
    return Connection(name, host, port, user, folder)


def load() -> list[Connection]:
    saved = _read(_settings_path(), {})
    rows = saved.get("connections")
    if not isinstance(rows, list):  # written before 0.16: one Forge server for all sandboxes
        names = saved.get("sandboxes")
        rows = [{"name": name, "host": saved.get("host"), "port": saved.get("port"), "user": name}
                for name in (names if isinstance(names, list) else [])]
    found: dict[str, Connection] = {}
    for row in rows:
        try:
            entry = _checked(**row)
        except (TypeError, ValueError):
            continue
        found.setdefault(entry.name, entry)
    return list(found.values())


def find(name: str) -> Connection | None:
    return next((entry for entry in load() if entry.name == name), None)


def _save(entries: list[Connection]) -> None:
    _write(_settings_path(), {"connections": [asdict(entry) for entry in entries]})


def add(**fields: object) -> None:
    entry = _checked(**fields)
    with _lock:
        entries = load()
        if any(each.name == entry.name for each in entries):
            raise ValueError(f"There is already a connection named {entry.name}.")
        _save([*entries, entry])


def change(**fields: object) -> None:
    """The name stays: saved chats hold it."""
    entry = _checked(**fields)
    with _lock:
        _save([entry if each.name == entry.name else each for each in load()])


def remove(name: str) -> None:
    with _lock:
        _save([entry for entry in load() if entry.name != name])


def forget_identity(entry: Connection) -> None:
    """The next connection trusts the identity the server shows then."""
    host = entry.host.lower()
    server = host if entry.port == 22 else f"[{host}]:{entry.port}"
    path = known_hosts_path()
    with _lock:
        if not path.exists():
            return
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(line for line in lines if server not in line.split(" ", 1)[0].lower().split(",")),
                        encoding="utf-8", newline="")


def root_of(name: str) -> str:
    """The folder on the server that `/workspace` stands for in the address of a session's folder."""
    entry = find(name)
    return entry.folder if entry else str(WORKSPACE)


def native_path(cwd: str) -> str:
    """The folder as Claude Code sees it."""
    if not is_sandbox(cwd):
        return cwd
    place = parse(cwd)
    return str(PurePosixPath(root_of(place.sandbox)) / PurePosixPath(place.path).relative_to(WORKSPACE))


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
