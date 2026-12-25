"""The variables of a FreeRouter or API provider session where there is no PowerShell.

The same values as Get-ProviderVariables in tools/provider-env.ps1; tests/test_config_parity.py compares them.
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from src.freemodels_choices import BY_TIER
from src.provider_settings import load_key, saved
from src.ui.providers.provider_ids import API_PROVIDERS, API_TABLE, MODELS

_DEFAULT_WINDOW = 128000


def session_variables(url: str, models: dict, name: str, auth: str) -> dict[str, str | None]:
    tiers = {f"ANTHROPIC_DEFAULT_{tier.upper()}_MODEL": models.get(tier) for tier in MODELS}
    token = {
        "ANTHROPIC_AUTH_TOKEN": "local",
        "CLAUDE_CODE_ATTRIBUTION_HEADER": "0",
        "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
        "CLAUDE_CODE_AUTO_MODE_SERVER": "0",
        "CLAUDE_CODE_DISABLE_1M_CONTEXT": "1",
    }
    if auth == "api_key":
        token = dict.fromkeys(token)
    result = {"ANTHROPIC_BASE_URL": url, **token, **tiers, "CLAUDE_CODE_BRIDGE_ROUTER": name}
    if name == "FreeModels":
        result["ANTHROPIC_API_KEY"] = None
    return result


def provider_variables(provider: str) -> dict[str, str | None]:
    """Blocking. ValueError with a message for the person when the provider cannot be used."""
    bridge = f"http://127.0.0.1:{os.environ.get('BRIDGE_PORT') or '29654'}"
    entry = saved(provider)
    if provider == "freemodels":
        result = session_variables(f"{bridge}/freemodels", BY_TIER, "FreeModels", "bridge")
        window = entry.get("window") or _DEFAULT_WINDOW
    elif provider in API_PROVIDERS:
        spec = API_TABLE[provider]
        name, auth = spec["name"], spec["auth"]
        key, url = load_key(provider), str(entry.get("url") or "").rstrip("/").removesuffix("/v1")
        if not key or not url:
            raise ValueError(f"{name}: not set up. Add it under Connections.")
        address = urlsplit(url)
        if address.scheme != "https" and address.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError(f"{name}: an API provider needs an HTTPS URL.")
        models = {field: entry.get(field) or spec.get(field) for field in (*MODELS, "window")}
        result = session_variables(f"{bridge}/{provider}" if auth == "bridge" else url, models, name, auth)
        if auth == "token":
            result["ANTHROPIC_AUTH_TOKEN"] = key
        if auth == "api_key":
            result["ANTHROPIC_API_KEY"] = key
        window = models["window"] or (None if auth == "api_key" else _DEFAULT_WINDOW)
    else:
        raise ValueError("Unknown provider.")
    return {**result, "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(window) if window else None}
