"""What every Responses backend shares: Codex in upstream.py, the public API in openai_api.py."""
from __future__ import annotations

import json
from typing import Any

import httpx

from src.errors import QUOTA_CODES, BridgeError, upstream_error


class ResponsesClient:
    """Opens response streams. A subclass implements `_open` for its backend."""

    async def open(self, payload: dict[str, Any], session_id: str | None) -> httpx.Response:
        """Return an open 200 response. The caller closes it."""
        try:
            return await self._open(payload, session_id)
        except BridgeError as error:
            # Reasoning the backend cannot decrypt (another account, an old key) would fail every later
            # request of the session: send the history once more without it.
            items = payload.get("input") or []
            plain = [item for item in items if item.get("type") != "reasoning"]
            if error.status != 400 or "encrypted" not in error.message.lower() or len(plain) == len(items):
                raise
            return await self._open({**payload, "input": plain}, session_id)

    async def _open(self, payload: dict[str, Any], session_id: str | None) -> httpx.Response:
        raise NotImplementedError


async def read_failure(response: httpx.Response) -> BridgeError:
    """The error of a refused request, from its status and JSON body."""
    try:
        text = (await response.aread()).decode(errors="replace")
    except httpx.HTTPError:
        text = ""
    code, message, resets_at = "", text[:2000], None
    try:
        body = json.loads(text)
        detail = body.get("error") or body.get("detail") or body
        if isinstance(detail, dict):
            kind = str(detail.get("type") or "")  # a plan limit is named here
            code = kind if kind in QUOTA_CODES else str(detail.get("code") or kind)
            message = str(detail.get("message") or message)
            resets_at = detail.get("resets_at")
        else:
            message = str(detail)
    except (AttributeError, ValueError):
        pass
    return upstream_error(response.status_code, code, message or f"HTTP {response.status_code}",
                          response.headers.get("retry-after"), resets_at)
