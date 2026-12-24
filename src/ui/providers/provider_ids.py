"""The providers of the web UI, their tiers and their names."""
from __future__ import annotations

from src.freemodels_choices import PUBLIC_MODELS, is_public_model
from src.providers import api_providers

# Providers of their own until FreeRouter took them over: saved conversations still name them.
RETIRED = {"freellmapi": "FreeLLMAPI", "omniroute": "OmniRoute"}


class OpenIds(tuple):
    """Ids a picker lists, plus every well-formed FreeRouter id: named models come from its live list."""

    def __contains__(self, item: object) -> bool:
        return tuple.__contains__(self, item) or is_public_model(item)


FREEMODELS_MODELS = OpenIds(PUBLIC_MODELS)
FREEMODELS_LABELS = dict(PUBLIC_MODELS)
FREEMODELS_BY_TIER = {"haiku": "freemodels-light", "sonnet": "freemodels-standard",
                      "opus": "freemodels-heavy", "fable": "freemodels-extreme"}
FREEMODELS_TIER = {model: tier for tier, model in FREEMODELS_BY_TIER.items()}
# API key providers of providers.json: ids in file order, with the table entries that name them.
API_TABLE = api_providers()
API_PROVIDERS = tuple(API_TABLE)
PROVIDERS = ("freemodels", "codex", "claude", *API_PROVIDERS)
# Written into conversation records. FreeRouter keeps its former name there, so older conversations still match.
ORIGIN_NAMES = {"freemodels": "FreeModels",
                **{provider_id: entry["name"] for provider_id, entry in API_TABLE.items()}}
ORIGINS = {name: provider_id for provider_id, name in {**RETIRED, **ORIGIN_NAMES}.items()}
PROVIDER_LABELS = {"codex": "Codex", "claude": "Claude", "freemodels": "FreeRouter",
                   **{provider_id: entry["name"] for provider_id, entry in API_TABLE.items()}}
MODELS = ("haiku", "sonnet", "opus", "fable")
TIER_NAMES = {"haiku": "Light", "sonnet": "Standard", "opus": "Heavy", "fable": "Extreme"}
PLAIN_MODELS = ("haiku", "sonnet", "opus")


def in_use(provider: str, model: str | None) -> tuple[str, str | None]:
    """The provider and model a saved choice means now: a retired router's goes on at the same tier of FreeRouter."""
    if provider in RETIRED:
        return "freemodels", FREEMODELS_BY_TIER.get(model, "freemodels-standard")
    return provider, model
