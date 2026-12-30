"""Checks a model against FreeRouter's live list."""
from __future__ import annotations

from starlette.requests import Request

from src.errors import BridgeError
from src.freemodels_choices import canonical_model
from src.ui.providers.provider_ids import FREEMODELS_LABELS, FREEMODELS_MODELS


async def freemodels_rows(request: Request) -> list[dict]:
    """FreeRouter's tiers and named models with their availability; empty when it is not set up or does not answer."""
    try:
        return await request.app.state.freemodels.models()
    except BridgeError:
        return []


def tier_row(tiers: list[dict], model: str) -> dict | None:
    model = canonical_model(model)
    return next((row for row in tiers if row.get("id") == model), None)


async def check_model(request: Request, provider: str, model: str) -> None:
    """FreeRouter has its own model ids and only serves the ones that are available now."""
    if provider == "freemodels":
        if model not in FREEMODELS_MODELS:
            raise BridgeError(400, "Choose a supported FreeRouter model.")
        row = tier_row(await request.app.state.freemodels.models(), model)
        if not row or not row.get("available"):
            label = FREEMODELS_LABELS.get(model, model)
            raise BridgeError(409, f"FreeRouter has no route for {label} right now.")
    elif model in FREEMODELS_MODELS:
        raise BridgeError(400, "That model belongs to FreeRouter.")
