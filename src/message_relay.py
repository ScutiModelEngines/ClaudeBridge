"""Relays the Anthropic Messages API to a backend that speaks the Responses API."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing

import anyio
import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from src.answer_log import log_failure, log_success
from src.documents import inline_pdf_documents
from src.errors import BridgeError
from src.opening import Opening
from src.ui.providers.failover_settings import approved
from src.ui.sessions.failover import Attempt, decide, error_class
from src.request_body import read_json
from src.request_map import count_tokens, to_codex
from src.responses_client import ResponsesClient
from src.sse import sse_events, with_idle_ticks
from src.stream_map import Event, StreamTranslator

PING: Event = ("ping", {"type": "ping"})
SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


class _RelayResponse(StreamingResponse):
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
        pass
    for event in translator.end():  # empty when the stream finished properly
        yield _frame(event)
    if translator.error:
        log_failure(translator.error)
    else:
        log_success(translator.message, opening.response())


class MessageRelay:
    def __init__(self, client: ResponsesClient, tiers: Callable[[], dict[str, str]], http: httpx.AsyncClient,
                 ping_interval: float) -> None:
        self._client = client
        self._tiers = tiers
        self._http = http
        self._ping_interval = ping_interval
        self.alternate: tuple[str, MessageRelay] | None = None

    async def messages(self, request: Request) -> Response:
        raw = await read_json(request)
        eligible = all(isinstance(m, dict) and (isinstance(m.get("content"), str) or
                       isinstance(m.get("content"), list) and all(isinstance(b, dict) and b.get("type") == "text"
                       for b in m["content"])) for m in raw.get("messages", []))
        body = await inline_pdf_documents(raw, self._http)
        session = request.headers.get("x-claude-code-session-id", "")
        session = session if SESSION_ID.fullmatch(session) else None
        payload, names = to_codex(body, session, await asyncio.to_thread(self._tiers))
        start = asyncio.get_running_loop().time()
        try:
            return await self._answer(payload, names, session, body.get("stream") is True)
        except BridgeError as error:
            if not self.alternate or error.status not in (429, 529) or request.headers.get("x-bridge-failover") != "eligible":
                raise
            if not eligible or not body.get("stream"):
                raise
            target, relay = self.alternate
            source = "codex" if target == "openai" else "openai"
            model = payload["model"]
            allowed = [d for d in await asyncio.to_thread(approved) if d.provider == target and d.model == model]
            remaining = 600 - (asyncio.get_running_loop().time() - start)
            attempt = Attempt(source, model, error_class(error.status), deadline_left=remaining)
            if not decide(True, attempt, allowed, [], {}).next or await request.is_disconnected():
                raise
            async with asyncio.timeout(remaining):
                response = await relay._answer(payload, names, session, body.get("stream") is True)
            response.headers["X-Bridge-Answered-By"] = target
            return response

    async def _answer(self, payload, names, session, streaming: bool) -> Response:
        translator = StreamTranslator(payload["model"], names, replay="include" in payload)
        if streaming:
            # A quick failure keeps its HTTP status. A slow call starts the stream, so the client gets pings.
            opening = Opening(self._client.open(payload, session))
            if await opening.wait(self._ping_interval):
                opening.response()
            return _RelayResponse(_frames(translator, opening, self._ping_interval), opening)
        upstream = await self._client.open(payload, session)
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

    async def count_tokens(self, request: Request) -> Response:
        body = await read_json(request)
        return JSONResponse({"input_tokens": count_tokens(body, None, await asyncio.to_thread(self._tiers))})
