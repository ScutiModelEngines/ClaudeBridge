"""The public model ids of FreeRouter: four tiers and any named model of its live list."""
import re

TIERS = {"light": "Light", "standard": "Standard", "heavy": "Heavy", "extreme": "Extreme"}
PUBLIC_MODELS = {f"freemodels-{tier}": label for tier, label in TIERS.items()}
TIER_IDS = frozenset(PUBLIC_MODELS)
SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_PUBLIC_ID = re.compile(r"freemodels-[a-z0-9][a-z0-9-]{0,79}")


def is_public_model(model: object) -> bool:
    return isinstance(model, str) and _PUBLIC_ID.fullmatch(model) is not None
