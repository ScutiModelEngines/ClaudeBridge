"""HTTP routes: the Anthropic Messages API in front of the Codex backend."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

import anyio
import httpx
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from src.auth import AuthStore
from src.errors import BridgeError
from src.request_map import to_codex
from src.stream_map import Event, StreamTranslator
from src.tiers import load_tiers
from src.upstream import CodexClient, sse_events, with_idle_ticks

MAX_BODY = 64 * 1024 * 1024
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
LOG_LIMIT = 300  # characters of an error message
log = logging.getLogger("uvicorn.error")  # shown in the bridge window


def log_failure(error: BridgeError) -> None:
    """One line per failure: status and message only, never headers, tokens or request bodies."""
    log.warning("%s %s", error.status, " ".join(error.message.split())[:LOG_LIMIT])


class LocalOnly:
    """Refuse browser pages (Origin header) and DNS rebinding (foreign Host header)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            host = headers.get(b"host", b"").decode("latin-1").rsplit(":", 1)[0]
            if b"origin" in headers or host not in LOCAL_HOSTS:
                error = BridgeError(403, "Only local, non-browser clients may use the bridge.")
                await JSONResponse(error.body(), 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class RelayResponse(StreamingResponse):
    """An event stream that always closes the upstream response, also when the client disconnects."""

    def __init__(self, frames: AsyncIterator[bytes], upstream: httpx.Response) -> None:
        super().__init__(frames, media_type="text/event-stream", headers={"cache-control": "no-cache"})
        self.upstream = upstream

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()
                await self.upstream.aclose()


def _frame(event: Event) -> bytes:
    name, data = event
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


async def _frames(translator: StreamTranslator, upstream: httpx.Response, interval: float) -> AsyncIterator[bytes]:
    for event in translator.start():
        yield _frame(event)
    try:
        async with aclosing(with_idle_ticks(sse_events(upstream), interval)) as events:
            async for event in events:
                for out in [("ping", {"type": "ping"})] if event is None else translator.feed(event):
                    yield _frame(out)
                if translator.done:
                    break
    except httpx.HTTPError:
        pass  # reported below as an early end
    for event in translator.end():  # empty when the stream finished properly
        yield _frame(event)
    if translator.error:
        log_failure(translator.error)


async def _read_body(request: Request) -> object:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise BridgeError(413, "The request body is larger than 64 MiB.")
    try:
        return json.loads(body)
    except ValueError as error:
        raise BridgeError(400, "The request body is not valid JSON.") from error


def build_app(auth_dir: Path, transport: httpx.AsyncBaseTransport | None = None, ping_interval: float = 15) -> Starlette:
    """Create the application. `transport` replaces the network in tests."""
    # The backend withholds response headers until the first output, so the read timeout is long.
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(30, read=600, write=60))
    codex = CodexClient(AuthStore(auth_dir, http), http)

    async def messages(request: Request) -> Response:
        body = await _read_body(request)
        session = request.headers.get("x-claude-code-session-id", "")
        session = session if SESSION_ID.fullmatch(session) else None
        payload, names = to_codex(body, session, await asyncio.to_thread(load_tiers))
        upstream = await codex.open(payload, session)
        translator = StreamTranslator(payload["model"], names)
        if body.get("stream") is True:
            return RelayResponse(_frames(translator, upstream, ping_interval), upstream)
        try:
            async for event in sse_events(upstream):
                translator.feed(event)
                if translator.done:
                    break
        except httpx.HTTPError:
            pass  # result() reports the early end
        finally:
            await upstream.aclose()
        return JSONResponse(translator.result())

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok"})

    async def failure(request: Request, error: BridgeError) -> Response:
        log_failure(error)
        headers = {"retry-after": error.retry_after} if error.retry_after else None
        return JSONResponse(error.body(), error.status, headers)

    @asynccontextmanager
    async def lifespan(app: Starlette):
        async with http:
            yield

    return Starlette(routes=[Route("/v1/messages", messages, methods=["POST"]), Route("/health", health)],
                     middleware=[Middleware(LocalOnly)], exception_handlers={BridgeError: failure}, lifespan=lifespan)
