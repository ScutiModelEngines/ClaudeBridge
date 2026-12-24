"""Whether a provider can be used now."""
from __future__ import annotations

import asyncio
import time

import httpx

from src.auth import AuthStore
from src.mcp_servers.router_settings import bridge_dir
from src.ui.providers.provider_ids import API_PROVIDERS
from src.ui.providers.provider_models import router_settings

_FRESH_SECONDS = 30


def _codex_ready() -> bool:
    return AuthStore(bridge_dir(), None).logged_in()


async def usable(provider: str) -> bool:
    """Claude always. Codex when the bridge is logged in. A router or API provider when it has a saved
    key and answers at its address, an API provider within 5 seconds."""
    if provider == "claude":
        return True
    if provider == "codex":
        return await asyncio.to_thread(_codex_ready)
    saved = await asyncio.to_thread(router_settings, provider)
    if not saved.get("key") or not isinstance(saved.get("url"), str) or not saved.get("url"):
        return False
    try:
        timeout = 5.0 if provider in API_PROVIDERS else 1.5
        async with httpx.AsyncClient(timeout=timeout) as client:
            await client.get(saved["url"])  # any answer, even a refusal, means the address is up
    except (httpx.HTTPError, ValueError):
        return False
    return True


class UsableCache:
    """`usable`, remembered; a stale answer is returned at once and renewed in the background, so the list never waits."""

    def __init__(self) -> None:
        self._answers: dict[str, tuple[float, bool]] = {}
        self._renewals: dict[str, asyncio.Task[None]] = {}

    async def get(self, provider: str) -> bool:
        now = time.monotonic()
        hit = self._answers.get(provider)
        if hit is None:
            ok = await usable(provider)
            self._answers[provider] = (now, ok)
            return ok
        if now - hit[0] >= _FRESH_SECONDS and provider not in self._renewals:
            self._renewals[provider] = asyncio.create_task(self._renew(provider))
        return hit[1]

    async def _renew(self, provider: str) -> None:
        try:
            self._answers[provider] = (time.monotonic(), await usable(provider))
        finally:
            self._renewals.pop(provider, None)
