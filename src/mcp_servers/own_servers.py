"""MCP servers the user added, in ~/.claude-bridge/own-mcp.json. Blocking.

Values of environment variables and headers are protected (src/protected_keys.py) and never leave through `rows`.
launch.py unprotects them when Claude Code starts a server, so no config file or session holds them.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

from src.bridge_folder import bridge_dir
from src.protected_keys import protect, unprotect

KINDS = ("command", "http", "sse")
STRATEGIES = ("priority", "round-robin")
FIELDS = {"kind", "command", "args", "url", "secrets", "accounts", "strategy"}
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


def accounts_of(entry: dict) -> list[dict]:
    """The accounts of a saved server; an older entry with top-level secrets is one account "Default"."""
    accounts = entry.get("accounts")
    if isinstance(accounts, list) and accounts:
        return [account for account in accounts if isinstance(account, dict)]
    return [{"name": "Default", "secrets": entry.get("secrets") or {}}]


def _checked_accounts(kind: str, fields: dict, kept: dict[str, dict[str, str]]) -> list[dict]:
    raw_accounts = fields.get("accounts")
    if raw_accounts is None:
        raw_accounts = [{"name": "Default", "secrets": fields.get("secrets", {})}]
    if not isinstance(raw_accounts, list) or not raw_accounts or len(raw_accounts) > 20:
        raise ValueError("accounts must be a list of 1 to 20 accounts.")
    accounts: list[dict] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_accounts, 1):
        if not isinstance(raw, dict) or raw.keys() - {"name", "secrets"}:
            raise ValueError("Each account needs a name and secrets.")
        name = _text(raw.get("name", f"Account {index}"), "The account name").strip() or f"Account {index}"
        if name.lower() in seen:
            raise ValueError(f"Two accounts are named {name}.")
        seen.add(name.lower())
        accounts.append({"name": name, "secrets": _checked_secrets(kind, raw.get("secrets", {}), kept.get(name, {}))})
    return accounts


def _checked(fields: dict, kept: dict[str, dict[str, str]]) -> dict:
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
    strategy = fields.get("strategy", "priority")
    if strategy not in STRATEGIES:
        raise ValueError("Unsupported strategy.")
    entry["strategy"] = strategy
    entry["accounts"] = _checked_accounts(kind, fields, kept)
    return entry


def checked(fields: dict) -> dict:
    """The saved shape of unsaved fields, to check them before adding."""
    return _checked(fields, {})


def free_name(base: str, taken: set[str]) -> str:
    """A name for a new server that is not taken: letters, digits, - and _, up to 32."""
    clean = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-_").lower() or "server"
    used = {each.lower() for each in (*taken, *load())} | _RESERVED
    for suffix in range(1, 1000):
        tag = "" if suffix == 1 else f"-{suffix}"
        candidate = clean[:32 - len(tag)].rstrip("-_") + tag
        if candidate and candidate not in used and not candidate.startswith("claudebridge-"):
            return candidate
    raise ValueError("No free name for the server.")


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
    kept = {account["name"]: account.get("secrets") or {} for account in accounts_of(old)} if same_kind else {}
    servers[name] = _checked(fields, kept)
    _write(servers)


def remove(name: str) -> None:
    """KeyError for an unknown name."""
    servers = _read()
    del servers[name]
    _write(servers)


def _rotation_counters() -> dict:
    try:
        counters = json.loads((bridge_dir() / "mcp-rotation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return counters if isinstance(counters, dict) else {}


def _next_index(name: str, count: int) -> int:
    index = _rotation_counters().get(name, 0)
    return index % count if isinstance(index, int) and not isinstance(index, bool) else 0


def next_account(name: str, entry: dict) -> str:
    """The account the next start will use."""
    accounts = accounts_of(entry)
    if len(accounts) <= 1 or entry.get("strategy") != "round-robin":
        return accounts[0].get("name", "Default")
    return accounts[_next_index(name, len(accounts))].get("name", "Default")


def rows() -> list[dict]:
    """What the page may see: the names of the secrets, never a value."""
    out = []
    for name, entry in load().items():
        command = entry.get("command", "")
        missing = entry.get("kind") == "command" and not shutil.which(command)
        accounts = [{"name": account.get("name", "Default"), "secrets": list(account.get("secrets") or {})}
                    for account in accounts_of(entry)]
        secrets = list(dict.fromkeys(key for account in accounts for key in account["secrets"]))
        out.append({"id": name, "name": name, "kind": entry.get("kind"), "command": command, "args": entry.get("args", []),
                    "url": entry.get("url", ""), "secrets": secrets, "accounts": accounts,
                    "strategy": entry.get("strategy", "priority"), "next_account": next_account(name, entry),
                    "description": entry.get("url") or " ".join([command, *entry.get("args", [])]),
                    "ready": not missing, "problem": f"Command not found: {command}" if missing else None})
    return out


def config_entry(name: str, entry: dict) -> dict:
    """The server as Claude Code reads it in an --mcp-config file."""
    if entry["kind"] == "command":
        return {"command": sys.executable, "args": [str(_LAUNCH), "run", name]}
    config = {"type": entry["kind"], "url": entry["url"]}
    if any(account.get("secrets") for account in accounts_of(entry)):
        config["headersHelper"] = f'"{sys.executable}" "{_LAUNCH}" headers {name}'
    return config


def opened_account(account: dict) -> dict[str, str]:
    """The unprotected values of one account. ValueError when one cannot be opened."""
    values = {name: unprotect(blob) for name, blob in (account.get("secrets") or {}).items()}
    lost = [name for name, value in values.items() if value is None]
    if lost:
        raise ValueError(f"The saved value of {', '.join(lost)} cannot be opened. Enter it again in ClaudeBridge.")
    return {name: value for name, value in values.items() if value is not None}


def opened_secrets(entry: dict) -> dict[str, str]:
    """The unprotected values of the first account."""
    return opened_account(accounts_of(entry)[0])


def _lock(path: Path) -> bool:
    """Creates the lock file; gives up after 5 seconds and removes a lock left by a crashed start."""
    deadline = time.monotonic() + 5
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return True
        except FileExistsError:
            if time.monotonic() > deadline:
                try:
                    path.unlink()
                except OSError:
                    pass
                deadline = time.monotonic() + 1
            time.sleep(0.02)
        except OSError:
            return False


def choose_account(name: str, entry: dict) -> dict:
    """The account for one start: the first for priority, the next in turn for round-robin."""
    accounts = accounts_of(entry)
    if len(accounts) <= 1 or entry.get("strategy") != "round-robin":
        return accounts[0]
    path = bridge_dir() / "mcp-rotation.json"
    lock = path.with_suffix(".lock")
    locked = _lock(lock)
    try:
        counters = _rotation_counters()
        index = _next_index(name, len(accounts))
        counters[name] = (index + 1) % len(accounts)
        bridge_dir().mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(counters, indent=2), encoding="utf-8")
        tmp.replace(path)
        return accounts[index]
    finally:
        if locked:
            try:
                lock.unlink()
            except OSError:
                pass
