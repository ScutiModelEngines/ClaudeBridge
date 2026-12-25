"""The providers a session can use, and a test of one."""
from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.default_models import DEFAULT, load_default
from src.errors import BridgeError
from src.ui.child_process import launch_claude
from src.ui.providers.model_probe import ModelProbe
from src.ui.providers.provider_environment import provider_environment
from src.ui.providers.provider_ids import FREEMODELS_LABELS, FREEMODELS_MODELS, PROVIDER_LABELS, PROVIDERS
from src.ui.providers.provider_models import models_and_labels
from src.ui.providers.provider_status import UsableCache, usable
from src.ui.request_fields import json_body, text_field
from src.ui.routes.freemodels_check import freemodels_rows, tier_row


class ProviderRoutes:
    def __init__(self) -> None:
        self._usable = UsableCache()
        self._models = ModelProbe(provider_environment, launch_claude)

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/providers", self.providers),
            Route("/test", self.test, methods=["POST"]),
        ]

    async def providers(self, request: Request) -> Response:
        rows = []
        selectable = [provider for provider in PROVIDERS if provider != "freemodels"]
        ready = dict(zip(selectable, await asyncio.gather(*(self._usable.get(provider) for provider in selectable))))
        for provider in PROVIDERS:
            models, labels = await asyncio.to_thread(models_and_labels, provider)
            default = await asyncio.to_thread(load_default, provider)
            row = {"id": provider, "label": PROVIDER_LABELS[provider], "models": models, "model_labels": labels}
            if provider in ready:
                row["usable"] = ready[provider]
            if provider == "freemodels":
                tiers = await freemodels_rows(request)
                if tiers:  # the live list, already ordered; pickers offer tiers and pinned models only
                    row["models"] = [item["id"] for item in tiers if "id" in item and item.get("group", 0) < 2]
                    row["model_labels"] = {item["id"]: item.get("label", item["id"]) for item in tiers if "id" in item}
                    row["model_groups"] = {item["id"]: item.get("group", 0) for item in tiers if "id" in item}
                if default and default not in list(row["models"]):  # an unpinned model is not in the short list
                    row["models"] = [*row["models"], default]
                available = {item.get("id") for item in tiers if item.get("available")}
                row["unavailable_models"] = [model for model in row["models"] if model not in available]
                row["usable"] = bool(available)
            if default:
                row["default_model"] = default if provider == "freemodels" else DEFAULT
            rows.append(row)
        return JSONResponse(rows)

    async def test(self, request: Request) -> Response:
        """Check a provider (no model: is it reachable) or one of its models (a one-word answer through Claude Code)."""
        body = await json_body(request, {"provider", "model"})
        provider = text_field("provider", body.get("provider"))
        if provider == "freemodels":
            try:
                tiers = await request.app.state.freemodels.models()
            except BridgeError as error:
                return JSONResponse({"ok": False, "message": error.message})
            if "model" not in body:
                ok = any(item.get("available") for item in tiers)
                return JSONResponse({"ok": ok, "message": "FreeRouter is available." if ok else "FreeRouter has no free route right now."})
            model = text_field("model", body["model"])
            if model not in FREEMODELS_MODELS:
                raise BridgeError(400, "Choose a supported FreeRouter model.")
            row = tier_row(tiers, model)
            if not row or not row.get("available"):
                label = FREEMODELS_LABELS.get(model, model)
                return JSONResponse({"ok": False, "message": f"FreeRouter has no route for {label} right now."})
            ok, message = await self._models.probe(provider, model)
            return JSONResponse({"ok": ok, "message": message})
        if "model" not in body:
            ok = await usable(provider)
            return JSONResponse({"ok": ok, "message": f"{PROVIDER_LABELS[provider]} is " + ("available." if ok else "not available.")})
        ok, message = await self._models.probe(provider, text_field("model", body["model"]))
        return JSONResponse({"ok": ok, "message": message})
