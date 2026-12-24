"""What the Connections dialog shows for each provider. Blocking.

Routers and API providers keep their URL, key, tier models and window in routers.json, as `setup.bat routers` does.
Codex keeps its login in the bridge's auth folder and its tier models in models.json. Claude Code signs itself in; its
tier models are in claude-models.json. A key is never returned, logged or put in an error message.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.auth import AuthStore
from src.model_updates import newer_model, newest_with, sort_models, split_older
from src.provider_settings import saved
from src.providers import api_providers
from src.tiers import MODEL_ID, load_claude_tiers, load_tiers
from src.ui.providers.provider_ids import MODELS

# The routers' names and defaults, as in tools/routers.ps1: change them together.
ROUTERS = {
    "freellmapi": {"name": "FreeLLMAPI", "url": "http://scutiserver1.local:29652", "window": 128000,
                   "opus": "auto:smart", "sonnet": "auto", "haiku": "auto:fast", "fable": "auto:smart"},
    "omniroute": {"name": "OmniRoute", "url": "http://scutiserver1.local:29651", "window": 128000,
                  "opus": "auto/smart", "sonnet": "auto/coding", "haiku": "auto/fast", "fable": "auto/smart"},
}
# FreeRouter chooses the model and its window itself. Its id is older than its name.
FREEROUTER = {"freemodels": {"name": "FreeRouter", "url": "http://scutiserver1.local:29659"}}
ON_LAN = {*ROUTERS, *FREEROUTER}


def key_providers() -> dict[str, dict]:
    """Every provider that is set up with a URL and a key: FreeRouter, the routers, then providers.json. Blocking."""
    return {**FREEROUTER, **ROUTERS, **api_providers()}


def key_row(provider_id: str, spec: dict, entry: dict) -> dict:
    """One router or API provider: the saved value where there is one, else the table's. No key."""
    has_key = bool(entry.get("key"))
    row: dict = {"id": provider_id, "name": spec["name"], "kind": "freerouter" if provider_id in FREEROUTER else "router" if provider_id in ROUTERS else "key",
                 "has_key": has_key, "ready": has_key and bool(entry.get("url")),
                 "tiers": any(tier in spec for tier in MODELS)}
    for field in ("url", *MODELS, "window"):
        row[field] = entry.get(field) or spec.get(field)
    return row


def codex_row(folder: Path, signing_in: bool) -> dict:
    """Codex: whether the bridge is signed in, its tier models and the models the account lists. Blocking.

    `models` are the current listed models; `old` are hidden ones and listed ones a higher version replaced."""
    # The bridge's own login may not have cached a list yet: Codex's default one is the next best.
    listed: set[str] = set()
    hidden: set[str] = set()
    for cache in (folder / "models_cache.json", Path.home() / ".codex" / "models_cache.json"):
        try:
            for entry in json.loads(cache.read_bytes())["models"]:
                if isinstance(entry.get("slug"), str) and MODEL_ID.fullmatch(entry["slug"]):
                    {"list": listed, "hide": hidden}.get(entry.get("visibility"), set()).add(entry["slug"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if listed:
            break
    models, replaced = split_older(listed)
    shipped = load_tiers(defaults_only=True)  # recommended: the shipped pick, or its newer version when the catalog has one
    # A hidden id with no version (a placeholder such as gpt-reserve) is not a model to pick.
    old = sort_models(set(replaced) | {model for model in hidden if any(c.isdigit() for c in model)} - set(models))
    return {"id": "codex", "name": "Codex", "kind": "codex", "ready": AuthStore(folder, None).logged_in(),
            "signing_in": signing_in, "tiers": True, "models": models, "old": old,
            "recommended": {tier: newer_model(model, models) or model for tier, model in shipped.items()}, **load_tiers()}


def key_pick_row(provider_id: str, spec: dict, catalog: list[str] | None) -> dict:
    """An API provider whose tiers are picked from its catalog: the saved tiers, the lists and the recommended ids."""
    row = key_row(provider_id, spec, saved(provider_id))
    models, old = split_older({*(catalog or []), *(row[tier] for tier in MODELS if row.get(tier))})
    recommended = {tier: newest_with(models, tier) or newer_model(spec[tier], models) or spec[tier]
                   for tier in MODELS if spec.get(tier)}
    return {**row, "models": models, "old": old, "recommended": recommended}


def claude_row(catalog: list[str] | None = None) -> dict:
    """Claude: Claude Code signs itself in; the bridge only keeps which model each tier means. Blocking.

    The model lists come from the Anthropic catalog when it is known, plus the shipped and saved tier models."""
    tiers = load_claude_tiers()
    shipped = load_claude_tiers(defaults_only=True)
    models, old = split_older({*(catalog or []), *tiers.values(), *shipped.values()})
    recommended = {tier: newest_with(models, tier) or shipped.get(tier) for tier in MODELS}
    return {"id": "claude", "name": "Claude", "kind": "claude", "ready": True, "tiers": True,
            "models": models, "old": old,
            "recommended": {tier: model for tier, model in recommended.items() if model}, **tiers}
