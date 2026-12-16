"""Calls to a Responses backend (Codex here, the public API in openai_api.py) and SSE parsing."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Coroutine, TypeVar

import httpx

from src.auth import AuthStore, Credentials
from src.errors import QUOTA_CODES, BridgeError, upstream_error
from src.quota import PlanUse

# Not a public API: check with tools/probe.py when requests start to fail.
CODEX_URL = "https://chatgpt.com/backend-api/codex/responses"
ORIGINATOR = "claude-bridge"  # an honest identity, not the official client's
Item = TypeVar("Item")
TRANSIENT = {429, 500, 502, 503, 504, 529}
ATTEMPTS = 3
RETRY_AFTER_LIMIT = 5  # a longer wait belongs to the client, which can pause without holding the bridge call
RETRY_DELAYS = (0.5, 1.5)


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


class CodexClient(ResponsesClient):
    """Opens response streams on the Codex backend."""

    def __init__(self, auth: AuthStore, http: httpx.AsyncClient) -> None:
        self.auth = auth
        self.http = http
        self.plan = PlanUse()  # the plan use the backend reported last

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


class Opening:
    """A `CodexClient.open` call in progress, so the caller can send pings while it waits."""

    def __init__(self, call: Coroutine[Any, Any, httpx.Response]) -> None:
        self.task = asyncio.ensure_future(call)

    async def wait(self, timeout: float) -> bool:
        """Wait up to `timeout` seconds. True when the call has ended."""
        done, _ = await asyncio.wait({self.task}, timeout=timeout)
        return bool(done)

    def response(self) -> httpx.Response:
        """The open response of an ended call; raises its failure."""
        return self.task.result()

    async def close(self) -> None:
        """Stop a call that still runs, and close the response it produced."""
        self.task.cancel()  # no effect on an ended call
        await asyncio.wait({self.task})
        if not self.task.cancelled() and not self.task.exception():
            await self.task.result().aclose()


async def sse_events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """Yield the JSON object of each server-sent event."""
    buffer = b""
    data: list[bytes] = []
    async for chunk in response.aiter_bytes():
        # Split on newline only: httpx line splitting also breaks on U+2028, which JSON text may contain.
        *lines, buffer = (buffer + chunk).split(b"\n")
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                event = _decode(data)
                data = []
                if event:
                    yield event
    if buffer.startswith(b"data:"):
        data.append(buffer[5:].strip())
    if data and (event := _decode(data)):
        yield event


def _decode(data: list[bytes]) -> dict[str, Any] | None:
    try:
        value = json.loads(b"\n".join(data))
    except ValueError:  # includes "[DONE]"
        return None
    return value if isinstance(value, dict) else None


async def with_idle_ticks(source: AsyncIterator[Item], interval: float) -> AsyncIterator[Item | None]:
    """Pass items through and yield None after each `interval` seconds without one."""
    pending: asyncio.Future | None = None
    try:
        while True:
            pending = pending or asyncio.ensure_future(anext(source))
            ready, _ = await asyncio.wait({pending}, timeout=interval)
            if not ready:
                yield None
                continue
            finished, pending = pending, None
            try:
                yield finished.result()
            except StopAsyncIteration:
                return
    finally:
        if pending:
            pending.cancel()
            await asyncio.wait({pending})
