"""API key providers: the table in providers.json at the project root.

It maps an id to {name, url, auth, models_url, ask_guard, window, opus, sonnet, haiku, fable}. Blocking.
"""
from __future__ import annotations

import json
import re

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
