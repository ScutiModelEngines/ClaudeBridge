"""The model list a provider publishes, asked with the saved key at the saved address only."""
from __future__ import annotations

import asyncio
import re
import time

import httpx

from src.errors import BridgeError
from src.provider_settings import load_key, saved
from src.tiers import MODEL_ID
from src.ui.providers.connection_rows import ON_LAN, key_providers

NO_SPACES = re.compile(r"^[^\s\x00-\x1f\x7f]+$")
_CATALOG_SECONDS = 6 * 3600  # how long a fetched Anthropic model list is reused


async def listed_models(provider_id: str, spec: dict) -> list[str]:
    entry, key = await asyncio.to_thread(lambda: (saved(provider_id), load_key(provider_id)))
    listing = spec.get("models_url")
    auth = spec.get("auth")
    if provider_id not in ON_LAN and not listing:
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
               if isinstance(row.get("id"), str) and NO_SPACES.match(row["id"])
               and (auth != "bridge" or MODEL_ID.fullmatch(row["id"]))}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise BridgeError(502, "The model list could not be read.") from None
    return sorted(ids)[:2000]


class ModelCatalogs:
    """The lists fetched so far."""

    def __init__(self) -> None:
        self._known: dict[str, tuple[float, list[str]]] = {}

    def forget(self, provider_id: str) -> None:
        self._known.pop(provider_id, None)

    async def get(self, provider_id: str) -> list[str] | None:
        """A provider's model list, reused for a few hours; None without a saved key or when it cannot be read."""
        cached = self._known.get(provider_id)
        if cached and time.monotonic() - cached[0] < _CATALOG_SECONDS:
            return cached[1]
        spec = (await asyncio.to_thread(key_providers)).get(provider_id)
        try:
            ids = await listed_models(provider_id, spec) if spec else None
        except BridgeError:
            return None
        if ids:
            self._known[provider_id] = (time.monotonic(), ids)
        return ids or None
