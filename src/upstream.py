"""Calls to the Codex backend."""
from __future__ import annotations

import asyncio
from typing import Any

import httpx

from src.auth import AuthStore, Credentials
from src.errors import BridgeError
from src.quota import PlanUse
from src.responses_client import ResponsesClient, read_failure

# Not a public API: check with tools/probe.py when requests start to fail.
CODEX_URL = "https://chatgpt.com/backend-api/codex/responses"
ORIGINATOR = "claude-bridge"  # an honest identity, not the official client's
TRANSIENT = {429, 500, 502, 503, 504, 529}
ATTEMPTS = 3
RETRY_AFTER_LIMIT = 5  # a longer wait belongs to the client, which can pause without holding the bridge call
RETRY_DELAYS = (0.5, 1.5)


class CodexClient(ResponsesClient):
    """Opens response streams on the Codex backend."""

    def __init__(self, auth: AuthStore, http: httpx.AsyncClient) -> None:
        self.auth = auth
        self.http = http
        self.plan = PlanUse()

    async def _open(self, payload: dict[str, Any], session_id: str | None) -> httpx.Response:
        credentials = await self.auth.credentials()
        for attempt in range(ATTEMPTS):
            response = await self._send(payload, session_id, credentials)
            if response.status_code == 401:
                await response.aclose()
                credentials = await self.auth.credentials(rejected=credentials.access_token)
                response = await self._send(payload, session_id, credentials)
            self.plan.update(response.headers)  # a refused request reports it too
            if response.status_code == 200:
                return response
            try:
                error = await read_failure(response)
            finally:
                await response.aclose()
            delay = _retry_delay(response, error, attempt)
            if delay is None or attempt == ATTEMPTS - 1:
                raise error
            await asyncio.sleep(delay)
        raise AssertionError("unreachable")

    async def _send(self, payload: dict[str, Any], session_id: str | None, credentials: Credentials) -> httpx.Response:
        headers = {"authorization": f"Bearer {credentials.access_token}", "originator": ORIGINATOR,
                   "user-agent": f"{ORIGINATOR}/0.1.0", "openai-beta": "responses=experimental",
                   "accept": "text/event-stream"}
        if credentials.account_id:
            headers["ChatGPT-Account-Id"] = credentials.account_id
        if session_id:
            headers["session-id"] = session_id
        request = self.http.build_request("POST", CODEX_URL, json=payload, headers=headers)
        try:
            return await self.http.send(request, stream=True)
        except httpx.HTTPError as error:
            raise BridgeError(502, f"The model service did not answer ({type(error).__name__}).") from error


def _retry_delay(response: httpx.Response, error: BridgeError, attempt: int) -> float | None:
    """Wait before a retry, or None to pass a failure straight to the client. Streaming never starts before
    headers arrive, so retrying here cannot duplicate output."""
    if error.final or response.status_code not in TRANSIENT:
        return None
    raw = response.headers.get("retry-after")
    if raw and raw.isdigit():
        seconds = int(raw)
        return float(seconds) if 0 <= seconds <= RETRY_AFTER_LIMIT else None
    if response.status_code == 429:
        return None  # a rate limit without a short retry-after is left to the client's own backoff
    return RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
