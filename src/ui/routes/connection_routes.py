"""The Connections dialog: set up, sign in, and look for newer models."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from threading import Lock
from urllib.parse import urlparse

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.app import _read_body
from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.model_updates import updates
from src.providers import delete, save, saved
from src.tiers import CLAUDE_MODEL_ID, MODEL_ID, ROOT, load_claude_tiers, load_tiers
from src.ui.providers.codex_login import CodexLogin
from src.ui.providers.connection_rows import ON_LAN, claude_row, codex_row, key_pick_row, key_providers, key_row
from src.ui.providers.model_catalog import NO_SPACES, ModelCatalogs, listed_models
from src.ui.providers.provider_ids import MODELS

PICKERS = ("openai", "anthropic", "deepseek", "minimax")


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
        body = await _read_body(request)
        if not isinstance(body, dict):
            raise BridgeError(400, "The request body must be a JSON object.")
        if request.path_params["id"] == "codex":
            return await self._save_codex(body)
        if request.path_params["id"] == "claude":
            return await self._save_claude(body)
        provider_id, spec = await self._spec(request)
        known = tuple(tier for tier in MODELS if tier in spec)
        allowed = {"url", "key", "window", *known}
        if set(body) - allowed or "url" not in body:
            raise BridgeError(400, "url is required, and only known fields are allowed.")
        url = clean_url(body["url"], plain_http=provider_id in ON_LAN)
        gpt_only = spec.get("auth") == "bridge"  # the bridge sends GPT ids only
        key = body.get("key")
        if key is not None and (not isinstance(key, str) or not NO_SPACES.match(key)):
            raise BridgeError(400, "key must not be empty or contain spaces.")
        for tier in known:
            if tier in body and (not isinstance(body[tier], str) or not NO_SPACES.match(body[tier])):
                raise BridgeError(400, f"{tier} must not be empty or contain spaces.")
            if gpt_only and tier in body and not MODEL_ID.fullmatch(body[tier]):
                raise BridgeError(400, f"{tier} needs a gpt- model id.")
            if spec.get("auth") == "api_key" and tier in body and not CLAUDE_MODEL_ID.fullmatch(body[tier]):
                raise BridgeError(400, f"{tier} needs a claude- model id.")
        if "window" in body and (type(body["window"]) is not int or body["window"] <= 0):
            raise BridgeError(400, "window must be a positive integer.")

        def write() -> dict:
            # Both router forms can save at once. Serialize the read-modify-write in the worker.
            with self._writes:
                current = key_row(provider_id, spec, saved(provider_id))
                window = body.get("window") or current["window"]
                save(provider_id, url=url, key=key, window=int(window) if window else None,
                     tiers={tier: body.get(tier) or current[tier] for tier in known})
                return key_row(provider_id, spec, saved(provider_id))

        try:
            row = await asyncio.to_thread(write)
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
        except OSError:
            raise BridgeError(503, "Unable to save the connection.") from None
        return JSONResponse(row)

    async def _save_codex(self, body: dict) -> Response:
        if not body or set(body) - set(MODELS) or any(
                not isinstance(model, str) or not MODEL_ID.fullmatch(model) for model in body.values()):
            raise BridgeError(400, "Each tier needs a gpt- model id.")

        def write() -> dict:
            (ROOT / "models.json").write_text(json.dumps({**load_tiers(), **body}), encoding="utf-8")
            return codex_row(bridge_dir(), self._codex_login.running)

        try:
            return JSONResponse(await asyncio.to_thread(write))
        except OSError:
            raise BridgeError(503, "Unable to save models.json.") from None

    async def _save_claude(self, body: dict) -> Response:
        if not body or set(body) - set(MODELS) or any(
                not isinstance(model, str) or not CLAUDE_MODEL_ID.fullmatch(model) for model in body.values()):
            raise BridgeError(400, "Each tier needs a claude- model id.")

        def write() -> dict:
            (ROOT / "claude-models.json").write_text(json.dumps({**load_claude_tiers(), **body}), encoding="utf-8")
            return claude_row()

        try:
            return JSONResponse(await asyncio.to_thread(write))
        except OSError:
            raise BridgeError(503, "Unable to save claude-models.json.") from None

    async def remove(self, request: Request) -> Response:
        provider_id, _ = await self._spec(request)

        def remove() -> None:
            with self._writes:
                delete(provider_id)

        await asyncio.to_thread(remove)
        return Response(status_code=204)

    async def login(self, request: Request) -> Response:
        await self._codex_login.start()
        return JSONResponse({"signing_in": True}, status_code=202)

    async def claude_login(self, request: Request) -> Response:
        """Opens `claude /login` in a terminal tab: Claude Code owns its login and asks its questions there."""
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("ANTHROPIC", "CLAUDE_CODE_"))}
        if shutil.which("claude") is None:
            raise BridgeError(409, "Claude Code is not installed. Run setup.bat to install it.")
        argv = (["wt", "-w", "claude-bridge", "new-tab", "--title", "Claude login", "claude", "/login"]
                if shutil.which("wt") else ["cmd", "/c", "start", "Claude login", "claude", "/login"])
        try:
            await asyncio.to_thread(subprocess.Popen, argv, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            raise BridgeError(503, "The terminal could not start.") from None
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
