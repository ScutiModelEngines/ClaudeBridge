"""FreeModels public choice views: tiers and named models built from registry rows."""
from __future__ import annotations

from src import freemodels_registry as registry_module
from src.freemodels_choices import LABELS, PUBLIC_MODELS, matches

TIERS = registry_module.TIERS


class ChoiceViews:
    """Builds the public tier and model choice lists from registry rows."""

    def __init__(self, registry) -> None:
        self.registry = registry

    @staticmethod
    def tiers_from_rows(rows: list[dict]) -> list[dict]:
        return [{"id": registry_module.public_model_id(tier), "label": LABELS[tier],
                 "available": any(row.get("smart_eligible") and row.get("tier") == tier for row in rows)}
                for tier in TIERS]

    @staticmethod
    def models_from_rows(rows: list[dict]) -> list[dict]:
        eligible = [row for row in rows if row["smart_eligible"]]
        return [{"id": model, "label": LABELS[choice], "available": any(
            matches(choice, row["router"], row["model_id"], row["tier"],
                    allow_flat=row.get("imported", False), catalog_name=row.get("catalog_name")) for row in eligible)}
                for model, choice in PUBLIC_MODELS.items()]

    async def choices(self) -> dict:
        rows = await self.registry.list_candidates(cached=True)
        return {"models": self.models_from_rows(rows), "tiers": self.tiers_from_rows(rows)}

    async def tiers(self) -> list[dict]:
        return (await self.choices())["tiers"]

    async def models(self) -> list[dict]:
        return (await self.choices())["models"]

    @staticmethod
    def tier_from_model(model: object) -> str | None:
        return PUBLIC_MODELS.get(model) if isinstance(model, str) else None
