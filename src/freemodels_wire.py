"""FreeModels wire helpers: frames, HTTP body/JSON parsing, logging and the event stream response."""
from __future__ import annotations

import json
import logging
import re
import secrets
import time
from typing import Any, AsyncIterator

import anyio
import httpx
from starlette.requests import Request
from starlette.responses import StreamingResponse

from src.errors import BridgeError
from src.mcp_servers import router_settings
from src.upstream import Opening

MAX_BODY = 64 * 1024 * 1024
MAX_BENCH_ROUTES = 200
MAX_MAX_REQUESTS = 200
MAX_TIMEOUT = 600
MAX_ERROR_BYTES = 64 * 1024
PROBE_TOOL = "freemodels_probe"

SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_COMBO = re.compile(r"^(?:combo/|auto$|auto/|auto:|default$)", re.I)

log = logging.getLogger("uvicorn.error")


def _base_url(url: str) -> str:
    base = str(url).rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def _valid_token(value: object) -> bool:
    return isinstance(value, str) and bool(value) and not _CONTROL.search(value) and len(value) <= 1024


def _find_router(name: str) -> router_settings.Router | None:
    try:
        routers = router_settings.load(names=router_settings.SOURCES)
    except Exception:
        return None
    for entry in routers:
        if entry.name == name:
            return entry
    return None


def _elapsed_ms(started: float) -> float:
    return max(0.0, (time.monotonic() - started) * 1000.0)


def _frame(event: tuple[str, dict]) -> bytes:
    name, data = event
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


def _ping_frame() -> bytes:
    return _frame(("ping", {"type": "ping"}))


def _error_frame(error: BridgeError) -> bytes:
    return _frame(("error", error.body()))


def _event_frame(event: dict[str, Any]) -> bytes:
    kind = event.get("type")
    if kind == "error":
        return _frame(("error", event))
    return _frame((kind, event))


def _log_failure(error: BridgeError) -> None:
    log.warning("%s %s", error.status, " ".join(error.message.split())[:300])


def _log_success(message: dict[str, Any]) -> None:
    usage = message.get("usage") or {}
    log.info("%s in %s out %s", message.get("model"),
             usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0),
             usage.get("output_tokens", 0))


def _parse_json(data: str | bytes) -> object:
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


async def _chat_events(response: httpx.Response) -> AsyncIterator[dict]:
    """Read Chat Completions SSE. Stop at [DONE] even if the connection stays open."""
    buffer = b""
    data: list[bytes] = []
    async for chunk in response.aiter_bytes():
        *lines, buffer = (buffer + chunk).split(b"\n")
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                payload = b"\n".join(data)
                data.clear()
                if payload.strip() == b"[DONE]":
                    return
                event = _parse_json(payload)
                if isinstance(event, dict):
                    yield event
    if buffer.startswith(b"data:"):
        data.append(buffer[5:].strip())
    if data and isinstance(event := _parse_json(b"\n".join(data)), dict):
        yield event


async def _read_limited(response: httpx.Response, limit: int = MAX_ERROR_BYTES) -> str:
    chunks = bytearray()
    try:
        async for chunk in response.aiter_bytes():
            chunks += chunk[:limit - len(chunks)]
            if len(chunks) >= limit:
                break
    except httpx.HTTPError:
        pass
    return chunks.decode("utf-8", errors="replace")


async def _read_json(request: Request) -> object:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise BridgeError(413, "The request body is larger than 64 MiB.")
    try:
        return json.loads(body)
    except RecursionError:
        raise BridgeError(400, "The request body is nested too deeply.") from None
    except ValueError as error:
        raise BridgeError(400, "The request body is not valid JSON.") from error


async def _body(request: Request, allowed: set[str], required: set[str] | None = None) -> dict:
    data = await _read_json(request)
    if not isinstance(data, dict):
        raise BridgeError(400, "The request body must be a JSON object.")
    if set(data) - allowed:
        raise BridgeError(400, "The request body has unsupported fields.")
    if required and required - set(data):
        raise BridgeError(400, f"Missing required fields: {', '.join(sorted(required - set(data)))}.")
    return data


def _require_ui(request: Request) -> None:
    if request.headers.get("x-bridge-ui") != "1":
        raise BridgeError(403, "The X-Bridge-UI header is required.")


def _scope(request: Request) -> str:
    session = request.headers.get("x-claude-code-session-id", "")
    return session if SESSION_ID.fullmatch(session) else ""


def _tool_ids(body: dict) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    messages = body.get("messages")
    if not isinstance(messages, list):
        return ids
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            value = block.get("id") if kind == "tool_use" else block.get("tool_use_id") if kind == "tool_result" else None
            if isinstance(value, str) and value and value not in seen:
                seen.add(value)
                ids.append(value)
    return ids


def _new_public_id() -> str:
    return "toolu_fm_" + secrets.token_hex(12)


class _FreeModelsStream(StreamingResponse):
    """An event stream that always closes the upstream response, also on client disconnect."""

    def __init__(self, frames: AsyncIterator[bytes], opening: Opening) -> None:
        super().__init__(frames, media_type="text/event-stream",
                         headers={"cache-control": "no-cache", "x-should-retry": "false"})
        self.opening = opening

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    await self.opening.close()
