"""Calls to the public OpenAI Responses API with the user's API key."""
from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import urlsplit

import httpx

from src.errors import BridgeError
from src.provider_settings import load_key, saved
from src.providers import api_providers
from src.responses_client import ResponsesClient, read_failure
from src.tiers import MODEL_ID

PROVIDER = "openai"
DEFAULT_URL = "https://api.openai.com"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
SETUP = "Set the OpenAI API key on the web UI Connections page or with: setup.bat routers"


def _entry() -> dict:
    """The provider's defaults from providers.json under the user's saved settings. Blocking."""
    return {**api_providers().get(PROVIDER, {}), **saved(PROVIDER)}


def openai_tiers() -> dict[str, str]:
    """Tier to model id, for a request that names a Claude model. Blocking."""
    entry = _entry()
    return {tier: entry[tier] for tier in ("opus", "sonnet", "haiku", "fable")
            if isinstance(entry.get(tier), str) and MODEL_ID.fullmatch(entry[tier])}


def _connection() -> tuple[str, str]:
    """The request URL and key. Blocking. The key goes only over https, or http on this machine."""
    base = str(_entry().get("url") or DEFAULT_URL).rstrip("/").removesuffix("/v1")
    parts = urlsplit(base)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOOPBACK):
        raise BridgeError(400, f"The OpenAI API URL must use https. {SETUP}", final=True)
    key = load_key(PROVIDER)
    if not key:
        raise BridgeError(401, f"No usable OpenAI API key. {SETUP}", final=True)
    return f"{base}/v1/responses", key


def _adjusted(payload: dict[str, Any], error: BridgeError) -> dict[str, Any] | None:
    """The payload without the reasoning option the API refused, or None. Models and accounts differ:
    not every model takes effort "max", and summaries need a verified organisation."""
    if error.status != 400:
        return None
    reasoning = payload.get("reasoning") or {}
    message = error.message.lower()
    if "summar" in message and "summary" in reasoning:
        return {**payload, "reasoning": {name: value for name, value in reasoning.items() if name != "summary"}}
    if reasoning.get("effort") == "max" and ("effort" in message or "'max'" in message):
        return {**payload, "reasoning": {**reasoning, "effort": "xhigh"}}
    return None


class OpenAIClient(ResponsesClient):
    """Opens response streams on the OpenAI API."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http  # does not follow redirects, so the key stays with the configured host

    async def _open(self, payload: dict[str, Any], session_id: str | None) -> httpx.Response:
        url, key = await asyncio.to_thread(_connection)
        headers = {"authorization": f"Bearer {key}", "user-agent": "claude-bridge/0.1.0",
                   "accept": "text/event-stream"}
        request = self.http.build_request("POST", url, json=payload, headers=headers)
        try:
            response = await self.http.send(request, stream=True)
        except httpx.HTTPError as error:
            raise BridgeError(502, f"The OpenAI API did not answer ({type(error).__name__}).") from error
        if response.status_code == 200:
            return response
        try:
            if response.status_code == 401:  # the API's message quotes part of the key: do not pass or log it
                raise BridgeError(401, f"The OpenAI API refused the key. {SETUP}", final=True)
            if response.is_redirect:
                raise BridgeError(502, "The OpenAI API address redirects. Set the final URL.", final=True)
            error = await read_failure(response)
        finally:
            await response.aclose()
        changed = _adjusted(payload, error)
        if changed is None:
            raise error
        return await self._open(changed, session_id)
