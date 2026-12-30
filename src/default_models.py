"""The model a new session of each provider starts on: default-models.json beside routers.json. Blocking.

tools/default-model.ps1 reads the same file for cli.bat sessions."""
from __future__ import annotations

import json
import re

from src.mcp_servers.router_settings import bridge_dir
from src.freemodels_choices import canonical_model
from src.provider_settings import write_json

# What a web session is set to when it runs on its provider's default model, in place of a tier.
DEFAULT = "default"
# It becomes a command line argument: no spaces, quotes or leading dash.
ANY_MODEL_ID = re.compile(r"[A-Za-z0-9~@][A-Za-z0-9._:/@\[\]~+-]{0,199}")
_FILE = "default-models.json"


def _saved() -> dict:
    try:
        data = json.loads((bridge_dir() / _FILE).read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_default(provider: str) -> str | None:
    model = _saved().get(provider)
    if provider == "freemodels" and isinstance(model, str):
        model = canonical_model(model)
    return model if isinstance(model, str) and ANY_MODEL_ID.fullmatch(model) else None


def save_default(provider: str, model: str | None) -> None:
    """Keep the provider's default model; None or "" forgets it."""
    data = _saved()
    if (data.get(provider) or None) == (model or None):
        return
    data.pop(provider, None)
    if model:
        data[provider] = model
    write_json(_FILE, data)


def model_argument(provider: str, model: str) -> str:
    """What Claude Code gets as its model: the id behind "default", Standard when none is saved any more."""
    return load_default(provider) or "sonnet" if model == DEFAULT else model


def offered(provider: str, model: str) -> str:
    """The model, or Standard for "default" on a provider that has none. FreeRouter names its models instead."""
    if model == DEFAULT and (provider == "freemodels" or not load_default(provider)):
        return "sonnet"
    return model
