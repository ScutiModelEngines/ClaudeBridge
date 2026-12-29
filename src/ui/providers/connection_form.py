"""The fields of the Connections dialog, checked. A bad one is a BridgeError 400."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from src.default_models import ANY_MODEL_ID
from src.errors import BridgeError
from src.freemodels_choices import is_public_model
from src.tiers import CLAUDE_MODEL_ID, MODEL_ID
from src.ui.providers.connection_rows import FREEROUTER
from src.ui.providers.model_catalog import NO_SPACES
from src.ui.providers.provider_ids import MODELS


@dataclass(frozen=True)
class ConnectionForm:
    url: str
    key: str | None = field(repr=False)
    window: int | None
    tiers: dict[str, str]


def clean_url(value: object, *, plain_http: bool = False) -> str:
    """A provider address without a trailing "/" or "/v1", and no credentials, query or fragment.
    Plain HTTP only for a router on the LAN (plain_http) or for localhost."""
    if not isinstance(value, str):
        raise BridgeError(400, "url must be an address.")
    try:
        parsed = urlparse(value.strip())
        host = parsed.hostname or ""
    except ValueError:
        raise BridgeError(400, "url must be a valid address.") from None
    if parsed.scheme not in ("http", "https") or not host:
        raise BridgeError(400, "url must be an http or https address.")
    if parsed.scheme == "http" and not plain_http and host not in ("localhost", "127.0.0.1"):
        raise BridgeError(400, "url must use https outside localhost.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise BridgeError(400, "url must not carry credentials, a query, or a fragment.")
    return parsed.geturl().rstrip("/").removesuffix("/v1")


def connection_form(body: dict, provider_id: str, spec: dict) -> ConnectionForm:
    known = [tier for tier in MODELS if tier in spec]
    if set(body) - {"url", "key", "window", *known} or "url" not in body:
        raise BridgeError(400, "url is required, and only known fields are allowed.")
    url = clean_url(body["url"], plain_http=provider_id in FREEROUTER)
    key = body.get("key")
    if key is not None and (not isinstance(key, str) or not NO_SPACES.match(key)):
        raise BridgeError(400, "key must not be empty or contain spaces.")
    tiers = {tier: body[tier] for tier in known if tier in body}
    for tier, model in tiers.items():
        if not isinstance(model, str) or not NO_SPACES.match(model):
            raise BridgeError(400, f"{tier} must not be empty or contain spaces.")
        if provider_id in FREEROUTER and not is_public_model(model):
            raise BridgeError(400, f"{tier} needs a FreeRouter model id, for example heavy or freerouter-qwen4.")
        if spec.get("auth") == "bridge" and not MODEL_ID.fullmatch(model):  # the bridge sends GPT ids only
            raise BridgeError(400, f"{tier} needs a gpt- model id.")
        if spec.get("auth") == "api_key" and not CLAUDE_MODEL_ID.fullmatch(model):
            raise BridgeError(400, f"{tier} needs a claude- model id.")
    window = body.get("window")  # null goes back to the default
    if window is not None and (type(window) is not int or window <= 0):
        raise BridgeError(400, "window must be a positive integer.")
    return ConnectionForm(url, key, window, tiers)


def default_model_field(provider_id: str, auth: str | None, value: object) -> str:
    """The model new sessions start on, any id the provider can take; empty for none."""
    if not isinstance(value, str):
        raise BridgeError(400, "The default model must be a string.")
    model = value.strip()
    if not model:
        return ""
    if provider_id in FREEROUTER:
        if not is_public_model(model):
            raise BridgeError(400, "The default model needs a FreeRouter model id, for example heavy or freerouter-qwen4.")
    elif provider_id == "codex" or auth == "bridge":  # the bridge sends GPT ids only
        if not MODEL_ID.fullmatch(model):
            raise BridgeError(400, "The default model needs a gpt- model id.")
    elif provider_id == "claude" or auth == "api_key":
        if not CLAUDE_MODEL_ID.fullmatch(model):
            raise BridgeError(400, "The default model needs a claude- model id.")
    if not ANY_MODEL_ID.fullmatch(model):
        raise BridgeError(400, "The default model is not a valid model id.")
    return model


def tier_form(body: dict, model_id: re.Pattern[str], prefix: str) -> dict[str, str]:
    if not body or set(body) - set(MODELS) or any(
            not isinstance(model, str) or not model_id.fullmatch(model) for model in body.values()):
        raise BridgeError(400, f"Each tier needs a {prefix} model id.")
    return body
