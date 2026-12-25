"""The public model ids of FreeRouter: four tiers and any named model of its live list."""
import json
import re

from src.provider_settings import saved

TIERS = {"light": "Light", "standard": "Standard", "heavy": "Heavy", "extreme": "Extreme"}
PUBLIC_MODELS = {f"freemodels-{tier}": label for tier, label in TIERS.items()}
TIER_IDS = frozenset(PUBLIC_MODELS)
BY_TIER = {"haiku": "freemodels-light", "sonnet": "freemodels-standard",
           "opus": "freemodels-heavy", "fable": "freemodels-extreme"}
SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_PUBLIC_ID = re.compile(r"freemodels-[a-z0-9][a-z0-9-]{0,79}")


def is_public_model(model: object) -> bool:
    return isinstance(model, str) and _PUBLIC_ID.fullmatch(model) is not None


def tier_overrides() -> dict[str, str]:
    """Tier id to the model that Connections sets for it; only the changed tiers. Blocking."""
    entry = saved("freemodels")
    return {public: entry[tier] for tier, public in BY_TIER.items()
            if is_public_model(entry.get(tier)) and entry[tier] != public}


def with_tier_model(body: bytes) -> bytes:
    """The request with its tier replaced by the model set for it. Blocking."""
    overrides = tier_overrides()
    if not overrides:
        return body
    try:
        request = json.loads(body)
        model = overrides.get(request["model"])
    except (ValueError, KeyError, TypeError, RecursionError):
        return body  # FreeRouter reports what is wrong with it
    return json.dumps({**request, "model": model}).encode() if model else body
