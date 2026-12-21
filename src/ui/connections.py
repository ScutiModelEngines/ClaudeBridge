"""The Connections modal of the web UI: what each provider needs before a session can use it.

Routers and API providers keep their URL, key, tier models and window in routers.json, as `setup.bat routers` does.
Codex keeps its login in the bridge's auth folder and its tier models in models.json. Claude Code signs itself in; its tier models are in claude-models.json.
A key is never returned, logged or put in an error message.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from threading import Lock
from urllib.parse import urlparse

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.app import _read_body
from src.auth import AuthStore
from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.model_updates import newer_model, newest_with, sort_models, split_older, updates
from src.providers import api_providers, delete, load_key, save, saved
from src.tiers import CLAUDE_MODEL_ID, MODEL_ID, ROOT, load_claude_tiers, load_tiers

TIERS = ("haiku", "sonnet", "opus", "fable")
# The routers' names and defaults, as in tools/routers.ps1: change them together.
ROUTERS = {
    "freellmapi": {"name": "FreeLLMAPI", "url": "http://scutiserver1.local:29652", "window": 128000,
                   "opus": "auto:smart", "sonnet": "auto", "haiku": "auto:fast", "fable": "auto:smart"},
    "omniroute": {"name": "OmniRoute", "url": "http://scutiserver1.local:29651", "window": 128000,
                  "opus": "auto/smart", "sonnet": "auto/coding", "haiku": "auto/fast", "fable": "auto/smart"},
}
# OpenCode is a FreeModels source only: no tier models, and its API speaks no Claude protocol.
ROUTERS["opencode"] = {"name": "OpenCode", "url": "http://scutiserver1.local:29655", "window": 128000}
ROUTERS["freeclaudecode"] = {"name": "FreeClaudeCode", "url": "http://scutiserver1.local:29657", "window": 128000}
ROUTERS["ninerouter"] = {"name": "9Router", "url": "http://scutiserver1.local:29658", "window": 128000}
ROUTERS["openllm"] = {"name": "OpenLLM", "url": "https://www.openllm.sh", "window": 128000}
_TIER_ID = re.compile(r"^[^\s\x00-\x1f\x7f]+$")
_LOGIN_SECONDS = 300
# Providers whose tier models are picked from their catalog.
PICKERS = ("openai", "anthropic", "deepseek", "minimax")
_CATALOG_SECONDS = 6 * 3600  # how long a fetched Anthropic model list is reused


def _table() -> dict[str, dict]:
    """Every provider that is set up with a URL and a key: the routers, then providers.json. Blocking."""
    return {**ROUTERS, **api_providers()}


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


def key_row(provider_id: str, spec: dict, entry: dict) -> dict:
    """One router or API provider: the saved value where there is one, else the table's. No key."""
    has_key = bool(entry.get("key"))
    row: dict = {"id": provider_id, "name": spec["name"], "kind": "router" if provider_id in ROUTERS else "key",
                 "has_key": has_key, "ready": has_key and bool(entry.get("url")),
                 "tiers": any(tier in spec for tier in TIERS)}
    for field in ("url", *TIERS, "window"):
        row[field] = entry.get(field) or spec.get(field)
    return row


def _codex_row(folder: Path, signing_in: bool) -> dict:
    """Codex: whether the bridge is signed in, its tier models and the models the account lists. Blocking.

    `models` are the current listed models; `old` are hidden ones and listed ones a higher version replaced."""
    # The bridge's own login may not have cached a list yet: Codex's default one is the next best.
    listed: set[str] = set()
    hidden: set[str] = set()
    for cache in (folder / "models_cache.json", Path.home() / ".codex" / "models_cache.json"):
        try:
            for entry in json.loads(cache.read_bytes())["models"]:
                if isinstance(entry.get("slug"), str) and MODEL_ID.fullmatch(entry["slug"]):
                    {"list": listed, "hide": hidden}.get(entry.get("visibility"), set()).add(entry["slug"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if listed:
            break
    models, replaced = split_older(listed)
    shipped = load_tiers(defaults_only=True)  # recommended: the shipped pick, or its newer version when the catalog has one
    # A hidden id with no version (a placeholder such as gpt-reserve) is not a model to pick.
    old = sort_models(set(replaced) | {model for model in hidden if any(c.isdigit() for c in model)} - set(models))
    return {"id": "codex", "name": "Codex", "kind": "codex", "ready": AuthStore(folder, None).logged_in(),
            "signing_in": signing_in, "tiers": True, "models": models, "old": old,
            "recommended": {tier: newer_model(model, models) or model for tier, model in shipped.items()}, **load_tiers()}


def _key_pick_row(provider_id: str, spec: dict, catalog: list[str] | None) -> dict:
    """An API provider whose tiers are picked from its catalog: the saved tiers, the lists and the recommended ids."""
    row = key_row(provider_id, spec, saved(provider_id))
    models, old = split_older({*(catalog or []), *(row[tier] for tier in TIERS if row.get(tier))})
    recommended = {tier: newest_with(models, tier) or newer_model(spec[tier], models) or spec[tier]
                   for tier in TIERS if spec.get(tier)}
    return {**row, "models": models, "old": old, "recommended": recommended}


def _claude_row(catalog: list[str] | None = None) -> dict:
    """Claude: Claude Code signs itself in; the bridge only keeps which model each tier means. Blocking.

    The model lists come from the Anthropic catalog when it is known, plus the shipped and saved tier models."""
    tiers = load_claude_tiers()
    shipped = load_claude_tiers(defaults_only=True)
    models, old = split_older({*(catalog or []), *tiers.values(), *shipped.values()})
    recommended = {tier: newest_with(models, tier) or shipped.get(tier) for tier in TIERS}
    return {"id": "claude", "name": "Claude", "kind": "claude", "ready": True, "tiers": True,
            "models": models, "old": old,
            "recommended": {tier: model for tier, model in recommended.items() if model}, **tiers}


class Connections:
    """The HTTP handlers of the Connections modal."""

    def __init__(self) -> None:
        self._login: asyncio.subprocess.Process | None = None
        self._reaper: asyncio.Task[None] | None = None
        self._starting = asyncio.Lock()
        self._writes = Lock()
        self._catalogs: dict[str, tuple[float, list[str]]] = {}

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

    def _signing_in(self) -> bool:
        return self._login is not None and self._login.returncode is None

    async def _spec(self, request: Request) -> tuple[str, dict]:
        provider_id = request.path_params["id"]
        spec = (await asyncio.to_thread(_table)).get(provider_id)
        if spec is None:
            raise BridgeError(404, "Unknown provider.")
        return provider_id, spec

    async def list(self, request: Request) -> Response:
        def rows() -> list[dict]:
            return [_codex_row(bridge_dir(), self._signing_in()),
                    _claude_row(),
                    *(key_row(provider_id, spec, saved(provider_id)) for provider_id, spec in _table().items())]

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
        known = tuple(tier for tier in TIERS if tier in spec)
        allowed = {"url", "key", "window", *known}
        if set(body) - allowed or "url" not in body:
            raise BridgeError(400, "url is required, and only known fields are allowed.")
        url = clean_url(body["url"], plain_http=provider_id in ROUTERS)
        gpt_only = spec.get("auth") == "bridge"  # the bridge sends GPT ids only
        key = body.get("key")
        if key is not None and (not isinstance(key, str) or not _TIER_ID.match(key)):
            raise BridgeError(400, "key must not be empty or contain spaces.")
        for tier in known:
            if tier in body and (not isinstance(body[tier], str) or not _TIER_ID.match(body[tier])):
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
        self._invalidate_source(request, provider_id)
        return JSONResponse(row)

    @staticmethod
    def _invalidate_source(request: Request, provider_id: str) -> None:
        if provider_id in ROUTERS:
            request.app.state.freemodels.registry.invalidate_discovery()

    async def _save_claude(self, body: dict) -> Response:
        if not body or set(body) - set(TIERS) or any(
                not isinstance(model, str) or not CLAUDE_MODEL_ID.fullmatch(model) for model in body.values()):
            raise BridgeError(400, "Each tier needs a claude- model id.")

        def write() -> dict:
            (ROOT / "claude-models.json").write_text(json.dumps({**load_claude_tiers(), **body}), encoding="utf-8")
            return _claude_row()

        try:
            return JSONResponse(await asyncio.to_thread(write))
        except OSError:
            raise BridgeError(503, "Unable to save claude-models.json.") from None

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

    async def _save_codex(self, body: dict) -> Response:
        if not body or set(body) - set(TIERS) or any(
                not isinstance(model, str) or not MODEL_ID.fullmatch(model) for model in body.values()):
            raise BridgeError(400, "Each tier needs a gpt- model id.")

        def write() -> dict:
            (ROOT / "models.json").write_text(json.dumps({**load_tiers(), **body}), encoding="utf-8")
            return _codex_row(bridge_dir(), self._signing_in())

        try:
            return JSONResponse(await asyncio.to_thread(write))
        except OSError:
            raise BridgeError(503, "Unable to save models.json.") from None

    async def remove(self, request: Request) -> Response:
        provider_id, _ = await self._spec(request)

        def remove() -> None:
            with self._writes:
                delete(provider_id)

        await asyncio.to_thread(remove)
        self._invalidate_source(request, provider_id)
        return Response(status_code=204)

    async def models(self, request: Request) -> Response:
        """The model ids of a provider's own list, asked with the saved key at the saved address only."""
        provider_id, spec = await self._spec(request)
        return JSONResponse({"models": await _provider_models(provider_id, spec)})

    async def updates(self, request: Request) -> Response:
        """Tier models that have a newer version in the provider's catalog, with the lists the pickers show.
        Only a hint: nothing is changed.

        Codex: the model list the bridge's Codex login cached. Claude, OpenAI: the provider's own list, asked with
        the saved key (Claude uses the Anthropic API key)."""
        provider_id = request.path_params["id"]
        if request.query_params.get("refresh"):  # the user asked for a fresh look at the catalog
            self._catalogs.pop("anthropic" if provider_id == "claude" else provider_id, None)
        if provider_id == "codex":
            row = await asyncio.to_thread(_codex_row, bridge_dir(), False)
            checked = bool(row["models"])
        elif provider_id == "claude":
            catalog = await self._catalog("anthropic")
            row = await asyncio.to_thread(_claude_row, catalog)
            checked = catalog is not None
        elif provider_id in PICKERS:
            _, spec = await self._spec(request)
            catalog = await self._catalog(provider_id)
            row = await asyncio.to_thread(_key_pick_row, provider_id, spec, catalog)
            checked = catalog is not None
        else:
            raise BridgeError(404, "Unknown provider.")
        tiers = {tier: row[tier] for tier in TIERS if row.get(tier)}
        return JSONResponse({"checked": checked, "models": row["models"], "old": row["old"],
                             "recommended": row["recommended"],
                             "updates": updates(tiers, [*row["models"], *row["old"]])})

    async def _catalog(self, provider_id: str) -> list[str] | None:
        """A provider's model list, reused for a few hours; None without a saved key or when it cannot be read."""
        cached = self._catalogs.get(provider_id)
        if cached and time.monotonic() - cached[0] < _CATALOG_SECONDS:
            return cached[1]
        spec = (await asyncio.to_thread(_table)).get(provider_id)
        try:
            ids = await _provider_models(provider_id, spec) if spec else None
        except BridgeError:
            return None
        if ids:
            self._catalogs[provider_id] = (time.monotonic(), ids)
        return ids or None

    async def login(self, request: Request) -> Response:
        """Runs `codex login` for the bridge's own auth folder; it opens the browser. The page polls the list."""
        async with self._starting:
            if not self._signing_in():
                program = shutil.which("codex")
                if not program:
                    raise BridgeError(409, "Codex CLI is not installed. Run setup.bat to install it.")
                folder = bridge_dir()
                await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
                try:
                    self._login = await asyncio.create_subprocess_exec(
                        program, "login", env={**os.environ, "CODEX_HOME": str(folder)},
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except OSError:
                    raise BridgeError(503, "Codex CLI could not start.") from None
                self._reaper = asyncio.create_task(self._end_login(self._login))
        return JSONResponse({"signing_in": True}, status_code=202)

    @staticmethod
    async def _end_login(process: asyncio.subprocess.Process) -> None:
        """A sign-in the person abandons is ended, so the button works again."""
        try:
            await asyncio.wait_for(process.wait(), _LOGIN_SECONDS)
        except TimeoutError:
            await _kill_tree(process)


async def _provider_models(provider_id: str, spec: dict) -> list[str]:
    """The model ids of a provider's own list, asked with the saved key at the saved address only."""
    entry, key = await asyncio.to_thread(lambda: (saved(provider_id), load_key(provider_id)))
    listing = spec.get("models_url")
    auth = spec.get("auth")
    if provider_id not in ROUTERS and not listing:
        return []
    if not key or not isinstance(entry.get("url"), str):
        raise BridgeError(409, "Save the URL and key first.")
    suffix = "?available=true" if provider_id == "freellmapi" else "?limit=1000" if auth == "api_key" else ""
    # OpenAI and Anthropic list at "<url>/v1/models": the saved address, so the key goes nowhere else.
    if auth in ("bridge", "api_key"):
        listing = None
    headers = ({"x-api-key": key, "anthropic-version": "2023-06-01"} if auth == "api_key"
               else {"Authorization": f"Bearer {key}"})
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
            answer = await client.get(listing or f"{entry['url']}/v1/models{suffix}", headers=headers)
        if answer.status_code in (401, 403):
            raise BridgeError(502, "The provider refused the key.")
        if answer.status_code != 200:
            raise BridgeError(502, f"The model list returned HTTP {answer.status_code}.")
        ids = {row["id"] for row in answer.json()["data"]
               if isinstance(row.get("id"), str) and _TIER_ID.match(row["id"])
               and (auth != "bridge" or MODEL_ID.fullmatch(row["id"]))}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise BridgeError(502, "The model list could not be read.") from None
    return sorted(ids)[:2000]


async def _kill_tree(process: asyncio.subprocess.Process) -> None:
    """End a sign-in and its child processes (a .cmd shim starts node). Windows taskkill walks the tree."""
    pid = getattr(process, "pid", None)
    if os.name == "nt" and isinstance(pid, int):
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/PID", str(pid), "/T", "/F",
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            await asyncio.wait_for(killer.wait(), 10)
        except (OSError, TimeoutError):
            pass
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
