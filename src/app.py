"""HTTP routes: the Anthropic Messages API in front of the Codex backend (/v1) and the OpenAI API (/openai/v1)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from contextlib import aclosing, asynccontextmanager, nullcontext
from pathlib import Path
from typing import AsyncIterator, Callable

import anyio
import httpx
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import BaseRoute, Route

from src.auth import AuthStore
from src.documents import inline_pdf_documents
from src.errors import BridgeError
from src.freemodels import FreeModels
from src.openai_api import OpenAIClient, openai_tiers
from src.quota import quota_note
from src.request_map import count_tokens, to_codex
from src.stream_map import Event, StreamTranslator
from src.tiers import load_tiers
from src.tray import windows_tray
from src.upstream import CodexClient, Opening, ResponsesClient, sse_events, with_idle_ticks
from src.version import fingerprint

PING: Event = ("ping", {"type": "ping"})
MAX_BODY = 64 * 1024 * 1024
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
LOG_LIMIT = 300  # characters of an error message
log = logging.getLogger("uvicorn.error")  # shown in the bridge window


def log_failure(error: BridgeError) -> None:
    """One line per failure: status and message only, never headers, tokens or request bodies."""
    log.warning("%s %s", error.status, " ".join(error.message.split())[:LOG_LIMIT])


def log_success(message: dict, upstream: httpx.Response) -> None:
    """One line per answer: model, token counts and plan use."""
    usage = message["usage"]
    cached = usage.get("cache_read_input_tokens", 0)
    quota = quota_note(upstream.headers)
    log.info("%s in %s (cached %s) out %s%s", message["model"], usage["input_tokens"] + cached, cached,
             usage["output_tokens"], f" | {quota}" if quota else "")


class LocalOnly:
    """Refuse foreign hosts and allow browser origins only for the same-origin UI."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            authority = headers.get(b"host", b"")
            host = authority.decode("latin-1").rsplit(":", 1)[0]
            same_origin_ui = scope["path"].startswith("/web") and headers.get(b"origin") == b"http://" + authority
            if host not in LOCAL_HOSTS or (b"origin" in headers and not same_origin_ui):
                error = BridgeError(403, "Only local, non-browser clients may use the bridge.")
                await JSONResponse(error.body(), 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class RelayResponse(StreamingResponse):
    """An event stream that always closes the upstream response, also when the client disconnects."""

    def __init__(self, frames: AsyncIterator[bytes], opening: Opening) -> None:
        super().__init__(frames, media_type="text/event-stream", headers={"cache-control": "no-cache"})
        self.opening = opening

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()
                await self.opening.close()


def _frame(event: Event) -> bytes:
    name, data = event
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


async def _frames(translator: StreamTranslator, opening: Opening, interval: float) -> AsyncIterator[bytes]:
    for event in translator.start():
        yield _frame(event)
    while not await opening.wait(interval):
        yield _frame(PING)
    try:
        loop = asyncio.get_running_loop()
        quiet_since = loop.time()  # last time something went to the client
        async with aclosing(with_idle_ticks(sse_events(opening.response()), interval)) as events:
            async for event in events:
                outputs = [] if event is None else translator.feed(event)
                # Ping when the backend is silent, and when it only sends events that give the client nothing.
                if event is None or (not outputs and loop.time() - quiet_since >= interval):
                    outputs = [PING]
                if outputs:
                    quiet_since = loop.time()
                for out in outputs:
                    yield _frame(out)
                if translator.done:
                    break
    except BridgeError as error:  # a failure that came after the stream started: no HTTP status is left to send
        for event in translator.fail(error):
            yield _frame(event)
    except httpx.HTTPError:
        pass  # reported below as an early end
    for event in translator.end():  # empty when the stream finished properly
        yield _frame(event)
    if translator.error:
        log_failure(translator.error)
    else:
        log_success(translator.message, opening.response())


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


def build_app(auth_dir: Path, transport: httpx.AsyncBaseTransport | None = None, ping_interval: float = 15,
              ui: bool = True, web_dir: Path | None = None, *, tray_port: int | None = None) -> Starlette:
    """Create the application. `transport` replaces the network in tests."""
    # The backend withholds response headers until the first output, so the read timeout is long.
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(30, read=600, write=60))
    codex = CodexClient(AuthStore(auth_dir, http), http)
    openai = OpenAIClient(http)
    freemodels = FreeModels(auth_dir, transport=transport, ping_interval=ping_interval)
    started = fingerprint()  # runs before the event loop serves requests

    async def relay(request: Request, client: ResponsesClient,
                    tiers: Callable[[], dict[str, str]]) -> Response:
        body = await inline_pdf_documents(await _read_body(request), http)
        session = request.headers.get("x-claude-code-session-id", "")
        session = session if SESSION_ID.fullmatch(session) else None
        payload, names = to_codex(body, session, await asyncio.to_thread(tiers))
        translator = StreamTranslator(payload["model"], names, replay="include" in payload)
        if body.get("stream") is True:
            # A quick failure keeps its HTTP status. A slow call starts the stream, so the client gets pings.
            opening = Opening(client.open(payload, session))
            if await opening.wait(ping_interval):
                opening.response()  # raises the failure
            return RelayResponse(_frames(translator, opening, ping_interval), opening)
        upstream = await client.open(payload, session)
        try:
            async for event in sse_events(upstream):
                translator.feed(event)
                if translator.done:
                    break
        except httpx.HTTPError:
            pass  # result() reports the early end
        finally:
            await upstream.aclose()
        result = translator.result()
        log_success(result, upstream)
        return JSONResponse(result)

    async def messages(request: Request) -> Response:
        return await relay(request, codex, load_tiers)

    async def openai_messages(request: Request) -> Response:
        return await relay(request, openai, openai_tiers)

    async def count(request: Request, tiers: Callable[[], dict[str, str]]) -> Response:
        body = await _read_body(request)
        return JSONResponse({"input_tokens": count_tokens(body, None, await asyncio.to_thread(tiers))})

    async def messages_count(request: Request) -> Response:
        return await count(request, load_tiers)

    async def openai_count(request: Request) -> Response:
        return await count(request, openai_tiers)

    async def health(request: Request) -> Response:
        # cli.bat reads "stale": the source files changed after this process started. "login": Codex can be used.
        # "pid": the web page tells a restarted bridge from the one it left.
        return JSONResponse({"status": "ok", "pid": os.getpid(), "stale": await asyncio.to_thread(fingerprint) != started,
                             "login": await asyncio.to_thread(codex.auth.logged_in)})

    async def quota(request: Request) -> Response:
        # The provider-picker mod reads this. Empty until the backend has answered once.
        return JSONResponse({"windows": codex.plan.windows})

    async def failure(request: Request, error: BridgeError) -> Response:
        log_failure(error)
        headers = {"retry-after": error.retry_after} if error.retry_after else {}
        if error.final:
            headers["x-should-retry"] = "false"  # the Anthropic SDK obeys it
        return JSONResponse(error.body(), error.status, headers)

    routes: list[BaseRoute] = [Route("/v1/messages", messages, methods=["POST"]), Route("/health", health),
                               Route("/v1/messages/count_tokens", messages_count, methods=["POST"]),
                               Route("/openai/v1/messages", openai_messages, methods=["POST"]),
                               Route("/openai/v1/messages/count_tokens", openai_count, methods=["POST"]),
                               Route("/freemodels/v1/messages", freemodels.messages, methods=["POST"]),
                               Route("/freemodels/v1/messages/count_tokens", freemodels.count_tokens,
                                     methods=["POST"]),
                               Route("/freemodels/route", freemodels.route_of),
                               Route("/quota", quota)]
    manager = None
    api = None
    if ui:
        from src.ui.api import UIApi, saved_history, ui_routes
        from src.ui.runner import SessionManager
        from src.ui.store import Store

        store = Store(auth_dir / "ui")
        manager = SessionManager(store, history=saved_history)
        freemodels.route_listeners.append(manager.freemodels_route)
        api = UIApi(manager, store)
        if web_dir is None:
            web_dir = Path(__file__).parents[1] / "web"
        routes.extend([
            Route("/web/api/freemodels", freemodels.ui_state),
            Route("/web/api/freemodels/choices", freemodels.ui_choices),
            Route("/web/api/freemodels/import/preview", freemodels.ui_import_preview, methods=["POST"]),
            Route("/web/api/freemodels/import", freemodels.ui_import, methods=["POST"]),
            Route("/web/api/freemodels/benchmark/preview", freemodels.ui_benchmark_preview, methods=["POST"]),
            Route("/web/api/freemodels/benchmark", freemodels.ui_benchmark_start, methods=["POST"]),
            Route("/web/api/freemodels/benchmark/{id}", freemodels.ui_benchmark_get),
            Route("/web/api/freemodels/benchmark/{id}", freemodels.ui_benchmark_delete, methods=["DELETE"]),
            Route("/web/api/freemodels/evidence", freemodels.ui_put_evidence, methods=["PUT"]),
            Route("/web/api/freemodels/pinned", freemodels.ui_put_pinned, methods=["PUT"]),
        ])
        routes.extend(ui_routes(api, web_dir))
            Route("/web/api/freemodels/admin", freemodels.ui_put_admin, methods=["PUT"]),
            Route("/web/api/freemodels/enable", freemodels.ui_enable_route, methods=["POST"]),

    @asynccontextmanager
    async def lifespan(app: Starlette):
        async with http:
            try:
                if manager is not None:
                    await manager.load()
                    if api is not None:
                        await api.repair_models()
                tray = windows_tray(tray_port, api.stop_soon) if tray_port is not None and api else nullcontext()
                async with tray:
                    yield
            finally:
                try:
                    if manager is not None:
                        await manager.shutdown()
                finally:
                    await freemodels.shutdown()

    app = Starlette(routes=routes,
                    middleware=[Middleware(LocalOnly)], exception_handlers={BridgeError: failure}, lifespan=lifespan)
    app.state.freemodels = freemodels
    return app
