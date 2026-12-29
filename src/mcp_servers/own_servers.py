"""MCP servers the user added, in ~/.claude-bridge/own-mcp.json. Blocking.

Values of environment variables and headers are protected (src/protected_keys.py) and never leave through `rows`.
launch.py unprotects them when Claude Code starts a server, so no config file or session holds them.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse

from src.bridge_folder import bridge_dir
from src.protected_keys import protect, unprotect

KINDS = ("command", "http", "sse")
FIELDS = {"kind", "command", "args", "url", "secrets"}
_LAUNCH = Path(__file__).resolve().with_name("launch.py")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
_RESERVED = {"claude-in-chrome", "computer-use", "workspace"}  # names Claude Code keeps for itself
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_HEADER = re.compile(r"[A-Za-z0-9-]+")
_LIMIT = 8000


def _read() -> dict[str, dict]:
    """ValueError for a broken file, so that a change never overwrites it."""
    try:
        data = json.loads((bridge_dir() / "own-mcp.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not all(isinstance(entry, dict) for entry in data.values()):
        raise ValueError("own-mcp.json is not a list of servers.")
    return data


def _write(servers: dict[str, dict]) -> None:
    bridge_dir().mkdir(parents=True, exist_ok=True)
    tmp = bridge_dir() / "own-mcp.json.tmp"
    tmp.write_text(json.dumps(servers, indent=2), encoding="utf-8")
    tmp.replace(bridge_dir() / "own-mcp.json")


def load() -> dict[str, dict]:
    try:
        return _read()
    except (OSError, ValueError):
        return {}


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or len(value) > _LIMIT or any(ord(char) < 32 or 0xD800 <= ord(char) < 0xE000 for char in value):
        raise ValueError(f"{label} must be one line of text.")
    return value.strip()


def _checked_url(value: object) -> str:
    url = _text(value, "The URL")
    try:
        parsed = urlparse(url)
        valid = parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username and not parsed.password
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Enter an http or https address without a user name or password. A key goes into a header.")
    return url


def _checked_secrets(kind: str, given: object, kept: dict[str, str]) -> dict[str, str]:
    """Protected values by name. An empty value keeps the saved one."""
    label, pattern = ("variable", _VARIABLE) if kind == "command" else ("header", _HEADER)
    if not isinstance(given, dict) or len(given) > 50:
        raise ValueError("secrets must be an object of names and values.")
    result = {}
    for name, value in given.items():
        if not pattern.fullmatch(name):
            raise ValueError(f"{name or 'An empty name'} is not a valid {label} name.")
        text = _text(value, f"The value of {name}")
        if text:
            blob = protect(text)
            if not blob:
                raise OSError("The value could not be protected.")
            result[name] = blob
        elif name in kept:
            result[name] = kept[name]
        else:
            raise ValueError(f"Enter a value for {name}.")
    return result


def _checked(fields: dict, kept: dict[str, str]) -> dict:
    kind = fields.get("kind")
    if kind not in KINDS:
        raise ValueError("Unsupported kind of server.")
    entry: dict = {"kind": kind}
    if kind == "command":
        entry["command"] = _text(fields.get("command"), "The command").strip('"')
        if not entry["command"]:
            raise ValueError("Enter a command.")
        args = fields.get("args", [])
        if not isinstance(args, list) or len(args) > 100:
            raise ValueError("args must be a list.")
        entry["args"] = [_text(arg, "Each argument") for arg in args]
    else:
        entry["url"] = _checked_url(fields.get("url"))
    entry["secrets"] = _checked_secrets(kind, fields.get("secrets", {}), kept)
    return entry


def add(name: object, fields: dict, taken: set[str]) -> str:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("A name has up to 32 letters, digits, - and _.")
    servers = _read()
    used = {each.lower() for each in (*servers, *taken)} | _RESERVED
    if name.lower() in used or name.lower().startswith("claudebridge-"):
        raise ValueError(f"The name {name} is taken.")
    _write({**servers, name: _checked(fields, {})})
    return name


def change(name: str, fields: dict) -> None:
    """KeyError for an unknown name."""
    servers = _read()
    old = servers[name]
    same_kind = (old.get("kind") == "command") == (fields.get("kind") == "command")
    servers[name] = _checked(fields, old.get("secrets") or {} if same_kind else {})
    _write(servers)


def remove(name: str) -> None:
    """KeyError for an unknown name."""
    servers = _read()
    del servers[name]
    _write(servers)


def rows() -> list[dict]:
    """What the page may see: the names of the secrets, never a value."""
    out = []
    for name, entry in load().items():
        command = entry.get("command", "")
        missing = entry.get("kind") == "command" and not shutil.which(command)
        out.append({"id": name, "name": name, "kind": entry.get("kind"), "command": command, "args": entry.get("args", []),
                    "url": entry.get("url", ""), "secrets": list(entry.get("secrets") or {}),
                    "description": entry.get("url") or " ".join([command, *entry.get("args", [])]),
                    "ready": not missing, "problem": f"Command not found: {command}" if missing else None})
    return out


def config_entry(name: str, entry: dict) -> dict:
    """The server as Claude Code reads it in an --mcp-config file."""
    if entry["kind"] == "command":
        return {"command": sys.executable, "args": [str(_LAUNCH), "run", name]}
    config = {"type": entry["kind"], "url": entry["url"]}
    if entry.get("secrets"):
        config["headersHelper"] = f'"{sys.executable}" "{_LAUNCH}" headers {name}'
    return config


def opened_secrets(entry: dict) -> dict[str, str]:
    """The unprotected values. ValueError when one cannot be opened."""
    values = {name: unprotect(blob) for name, blob in (entry.get("secrets") or {}).items()}
    lost = [name for name, value in values.items() if value is None]
    if lost:
        raise ValueError(f"The saved value of {', '.join(lost)} cannot be opened. Enter it again in ClaudeBridge.")
    return {name: value for name, value in values.items() if value is not None}
