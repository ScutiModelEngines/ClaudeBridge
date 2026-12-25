"""The Forge sandboxes the person already connects to with their own SSH config, as `ssh forge-projects`. Blocking."""
from __future__ import annotations

import re
from pathlib import Path

from src.ui.sandbox.forge_settings import DEFAULT_PORT
from src.ui.sandbox.place import SANDBOX_NAME

CONFIG = Path.home() / ".ssh" / "config"
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_LINE = re.compile(r'\s*(\w+)(?:\s*=\s*|\s+)"?(.*?)"?\s*')


def detected() -> dict[str, str]:
    """Sandbox name to host alias. A host is Forge's when it uses Forge's port or is called forge-..."""
    # shortcut: Include files and values set by a wildcard Host are not read, upgrade when someone keeps Forge there
    try:
        lines = CONFIG.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return {}
    hosts: list[tuple[str, dict[str, str]]] = []
    options: dict[str, str] = {}
    for line in lines:
        if line.lstrip().startswith("#") or not (match := _LINE.fullmatch(line)):
            continue
        name, value = match[1].lower(), match[2]
        if name in ("host", "match"):
            options = {}
            alias = value.split()[0] if name == "host" and value.split() else ""
            if _ALIAS.fullmatch(alias):
                hosts.append((alias, options))
        else:
            options.setdefault(name, value)  # ssh uses the first value too
    found: dict[str, str] = {}
    for alias, chosen in hosts:
        sandbox = chosen.get("user", "")
        if SANDBOX_NAME.fullmatch(sandbox) and (chosen.get("port") == str(DEFAULT_PORT) or alias.startswith("forge-")):
            found.setdefault(sandbox, alias)
    return found
