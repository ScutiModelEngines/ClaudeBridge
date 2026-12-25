"""The Connections dialog: set up, sign in, and look for newer models."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from threading import Lock

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.default_models import save_default
from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.model_updates import updates
from src.provider_settings import delete, save, saved
from src.request_body import read_json
from src.tiers import CLAUDE_MODEL_ID, MODEL_ID, ROOT, load_claude_tiers, load_tiers
from src.ui.providers.claude_login import open_claude_login
from src.ui.providers.codex_login import CodexLogin
from src.ui.providers.connection_form import connection_form, default_model_field, tier_form
from src.ui.providers.connection_rows import claude_row, codex_row, key_pick_row, key_providers, key_row
from src.ui.providers.model_catalog import ModelCatalogs, listed_models
from src.ui.providers.provider_ids import MODELS

PICKERS = ("openai", "anthropic", "deepseek", "minimax")


class ConnectionRoutes:
    def __init__(self) -> None:
        self._codex_login = CodexLogin()
        self._catalogs = ModelCatalogs()
        self._writes = Lock()

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/connections", self.list),
            Route("/connections/codex/login", self.login, methods=["POST"]),
            Route("/connections/claude/login", self.claude_login, methods=["POST"]),
            Route("/connections/{id}/models", self.models),
            Route("/connections/{id}/updates", self.updates),
            Route("/connections/{id}", self.save, methods=["PUT"]),
            Route("/connections/{id}", self.remove, methods=["DELETE"]),
        ]

    async def _spec(self, request: Request) -> tuple[str, dict]:
        provider_id = request.path_params["id"]
        spec = (await asyncio.to_thread(key_providers)).get(provider_id)
        if spec is None:
            raise BridgeError(404, "Unknown provider.")
        return provider_id, spec

    async def list(self, request: Request) -> Response:
        def rows() -> list[dict]:
            return [codex_row(bridge_dir(), self._codex_login.running),
                    claude_row(),
                    *(key_row(provider_id, spec, saved(provider_id)) for provider_id, spec in key_providers().items())]

        return JSONResponse({"providers": await asyncio.to_thread(rows)})

    async def save(self, request: Request) -> Response:
        body = await read_json(request)
        if not isinstance(body, dict):
            raise BridgeError(400, "The request body must be a JSON object.")
        provider_id = request.path_params["id"]
        spec = {} if provider_id in ("codex", "claude") else (await self._spec(request))[1]
        body = dict(body)
        model = default_model_field(provider_id, spec.get("auth"), body.pop("model")) if "model" in body else None
        if provider_id == "codex":
            return await self._save_tiers("codex", model, tier_form(body, MODEL_ID, "gpt-"), "models.json", load_tiers,
                                          lambda: codex_row(bridge_dir(), self._codex_login.running))
        if provider_id == "claude":
            return await self._save_tiers("claude", model, tier_form(body, CLAUDE_MODEL_ID, "claude-"), "claude-models.json",
                                          load_claude_tiers, claude_row)
        form = connection_form(body, provider_id, spec)

        def write() -> dict:
            # Both router forms can save at once. Serialize the read-modify-write in the worker.
            with self._writes:
                current = key_row(provider_id, spec, saved(provider_id))
                window = form.window or (spec.get("window") if "window" in body else current["window"])
                save(provider_id, url=form.url, key=form.key, window=int(window) if window else None,
                     tiers={tier: form.tiers.get(tier) or current[tier] for tier in MODELS if tier in spec})
                if model is not None:
                    save_default(provider_id, model)
                return key_row(provider_id, spec, saved(provider_id))

        try:
            row = await asyncio.to_thread(write)
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
        except OSError:
            raise BridgeError(503, "Unable to save the connection.") from None
        return JSONResponse(row)

    async def _save_tiers(self, provider_id: str, model: str | None, tiers: dict[str, str], file: str,
                          current: Callable[[], dict[str, str]], row: Callable[[], dict]) -> Response:
        def write() -> dict:
            with self._writes:
                (ROOT / file).write_text(json.dumps({**current(), **tiers}), encoding="utf-8")
                if model is not None:
                    save_default(provider_id, model)
            return row()

        try:
            return JSONResponse(await asyncio.to_thread(write))
        except OSError:
            raise BridgeError(503, f"Unable to save {file}.") from None

    async def remove(self, request: Request) -> Response:
        provider_id, _ = await self._spec(request)

        def remove() -> None:
            with self._writes:
                delete(provider_id)
                save_default(provider_id, None)

        await asyncio.to_thread(remove)
        return Response(status_code=204)

    async def login(self, request: Request) -> Response:
        await self._codex_login.start()
        return JSONResponse({"signing_in": True}, status_code=202)

    async def claude_login(self, request: Request) -> Response:
        await open_claude_login()
        return JSONResponse({"opened": True}, status_code=202)

    async def models(self, request: Request) -> Response:
        provider_id, spec = await self._spec(request)
        return JSONResponse({"models": await listed_models(provider_id, spec)})

    async def updates(self, request: Request) -> Response:
        """Tier models that have a newer version in the provider's catalog, with the lists the pickers show.
        Only a hint: nothing is changed.

        Codex: the model list the bridge's Codex login cached. Claude, OpenAI: the provider's own list, asked with
        the saved key (Claude uses the Anthropic API key)."""
        provider_id = request.path_params["id"]
        if request.query_params.get("refresh"):
            self._catalogs.forget("anthropic" if provider_id == "claude" else provider_id)
        if provider_id == "codex":
            row = await asyncio.to_thread(codex_row, bridge_dir(), False)
            checked = bool(row["models"])
        elif provider_id == "claude":
            catalog = await self._catalogs.get("anthropic")
            row = await asyncio.to_thread(claude_row, catalog)
            checked = catalog is not None
        elif provider_id in PICKERS:
            _, spec = await self._spec(request)
            catalog = await self._catalogs.get(provider_id)
            row = await asyncio.to_thread(key_pick_row, provider_id, spec, catalog)
            checked = catalog is not None
        else:
            raise BridgeError(404, "Unknown provider.")
        tiers = {tier: row[tier] for tier in MODELS if row.get(tier)}
        return JSONResponse({"checked": checked, "models": row["models"], "old": row["old"],
                             "recommended": row["recommended"],
                             "updates": updates(tiers, [*row["models"], *row["old"]])})
