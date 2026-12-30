"""The saved provider failover list: ~/.claude-bridge/failover.json. Blocking.

Holds the opt-in switch and the approved ordered destination pairs. The decision function that reads it
is pure (src/ui/sessions/failover.py). The file carries no secret: a destination is a provider and a model
id only. An unreadable file counts as the safe default, failover off with no destinations.
"""
from __future__ import annotations

import json

from src.bridge_folder import bridge_dir
from src.provider_settings import write_json
from src.ui.sessions.failover import Destination, normalize

FILE = "failover.json"
EMPTY = {"enabled": False, "destinations": []}


def _read() -> dict:
    try:
        data = json.loads((bridge_dir() / FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return dict(EMPTY)
    return data if isinstance(data, dict) else dict(EMPTY)


def _write(data: dict) -> None:
    bridge_dir().mkdir(parents=True, exist_ok=True)
    write_json(FILE, data)


def load() -> dict:
    """The saved switch and ordered destinations; anything broken reads as off and empty."""
    saved = _read()
    return {"enabled": saved.get("enabled") is True,
            "destinations": [destination.__dict__ for destination in normalize(saved.get("destinations"))]}


def save(enabled: bool, destinations: object) -> dict:
    """Write the switch and the ordered list atomically. FreeRouter rows and duplicates are dropped."""
    rows = [destination.__dict__ for destination in normalize(destinations)]
    _write({"enabled": bool(enabled), "destinations": rows})
    return {"enabled": bool(enabled), "destinations": rows}


def approved() -> tuple[Destination, ...]:
    """The destinations a failover may use, when the switch is on; empty when it is off."""
    saved = load()
    return normalize(saved["destinations"]) if saved["enabled"] else ()
