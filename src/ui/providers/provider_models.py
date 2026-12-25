"""Which models a provider has, and which provider a model or conversation belongs to. Blocking."""
from __future__ import annotations

import json

from src.default_models import DEFAULT, load_default
from src.mcp_servers.router_settings import bridge_dir
from src.tiers import load_claude_tiers, load_tiers
from src.ui.providers.provider_ids import (API_PROVIDERS, API_TABLE, FREEMODELS_BY_TIER, FREEMODELS_LABELS, FREEMODELS_MODELS,
                                           MODELS, PLAIN_MODELS, TIER_NAMES, in_use)


def is_plain(provider: str) -> bool:
    """An API provider without tier ids shows the plain model ids, like claude."""
    spec = API_TABLE.get(provider)
    return spec is not None and not any(tier in spec for tier in MODELS)


def tier_models(provider: str) -> dict[str, str]:
    """Tier to model id of one provider: the saved choice first, the table default behind it. Blocking. Reads no key."""
    if provider == "codex":
        return load_tiers()
    if provider == "freemodels":
        return dict(FREEMODELS_BY_TIER)
    saved = router_settings(provider)
    tiers = {tier: saved[tier] for tier in MODELS if isinstance(saved.get(tier), str)}
    spec = API_TABLE.get(provider)
    if spec:
        for tier in MODELS:
            default = spec.get(tier)
            if tier not in tiers and isinstance(default, str):
                tiers[tier] = default
    return tiers


def router_settings(provider: str) -> dict:
    """The saved router entry (it holds an encrypted key: callers read only the url and the tier ids)."""
    try:
        saved = json.loads((bridge_dir() / "routers.json").read_bytes().decode("utf-8-sig"))[provider]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return saved if isinstance(saved, dict) else {}


def models_and_labels(provider: str) -> tuple[tuple[str, ...], dict[str, str]]:
    """What a session can run on: the provider's own models or tiers, then its default model when one is saved."""
    models, labels = _models_and_labels(provider)
    default = load_default(provider)
    if default and provider != "freemodels":  # FreeRouter's default is one of its own models
        return (*models, DEFAULT), {**labels, DEFAULT: f"Default · {default}"}
    return models, labels


def _models_and_labels(provider: str) -> tuple[tuple[str, ...], dict[str, str]]:
    """Model ids and their labels. Claude and API providers without tier ids keep their own names;
    the others show the tier and the model behind it."""
    if provider == "claude":  # four tiers, each on the Claude model of claude-models.json
        tiers = load_claude_tiers()
        return MODELS, {model: TIER_NAMES[model] + (f" · {tiers[model]}" if model in tiers else "") for model in MODELS}
    if is_plain(provider):
        return PLAIN_MODELS, {model: model.title() for model in PLAIN_MODELS}
    if provider == "freemodels":
        return FREEMODELS_MODELS, dict(FREEMODELS_LABELS)
    tiers = tier_models(provider)
    labels = {model: TIER_NAMES[model] + (f" · {tiers[model]}" if model in tiers else "") for model in MODELS}
    return MODELS, labels


def guess_provider(model: str | None) -> tuple[str | None, str | None]:
    """Provider and tier that a model id belongs to, from the saved tier lists. (None, None) when unknown."""
    if not model:
        return None, None
    if model in FREEMODELS_MODELS:
        return "freemodels", model
    for provider in API_PROVIDERS:
        # A "bridge" provider takes the same GPT ids as Codex, an "api_key" one the same Claude ids as Claude:
        # only its origin record names it.
        if API_TABLE.get(provider, {}).get("auth") in ("bridge", "api_key"):
            continue
        for tier, known in tier_models(provider).items():
            if known == model:
                return provider, tier
        if load_default(provider) == model:
            return provider, DEFAULT
    codex = load_tiers()
    for tier in MODELS:
        if codex.get(tier) == model:
            return "codex", tier
    for provider in ("codex", "claude"):
        if load_default(provider) == model:
            return provider, DEFAULT
    if model.startswith("gpt-"):
        return "codex", None
    for tier in MODELS:
        if tier in model:
            return "claude", tier
    return None, None


def infer_provider(info: dict) -> tuple[str | None, str | None]:
    """Provider and tier of a conversation. The router record cli.bat keeps wins over the model id."""
    if info.get("model") in FREEMODELS_MODELS:
        return "freemodels", info["model"]
    if info["origin"]:
        if info["origin"] == "freemodels":
            model = info.get("model")
            if model in FREEMODELS_BY_TIER:
                return "freemodels", FREEMODELS_BY_TIER[model]
            return "freemodels", None
        tiers = tier_models(info["origin"])  # a retired router's saved tiers, if its entry is still there
        tier = next((tier for tier in MODELS if tiers.get(tier) == info["model"]), None)
        if tier is None and is_plain(info["origin"]):  # its model ids are Claude's own
            tier = next((name for name in PLAIN_MODELS if name in (info["model"] or "")), None)
        if tier is None and info["model"] and load_default(info["origin"]) == info["model"]:
            tier = DEFAULT
        return in_use(info["origin"], tier)
    return guess_provider(info["model"])
