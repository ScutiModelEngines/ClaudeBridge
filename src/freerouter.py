"""Relay to FreeRouter, the separate service that routes over the free model providers.

Claude Code keeps talking to the bridge under /freemodels, so the client key stays out of its environment. Provider and
model ids keep the name FreeModels: saved conversations and mods hold them.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Coroutine
from typing import Any

import anyio
import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from src.errors import BridgeError
from src.freemodels_choices import SESSION_ID, TIER_IDS, tier_overrides, with_tier_model
from src.freerouter_client import FreeRouterClient, refused
from src.request_body import read_body
from src.route_news import NO_ROUTE, RouteNews, RouteWatch

KEPT_HEADERS = ("content-type", "retry-after", "x-should-retry", "cache-control")
STATUS_TIMEOUT = httpx.Timeout(20, connect=5)
NO_STORE = {"cache-control": "no-store"}
log = logging.getLogger("uvicorn.error")


async def _unless_gone(request: Request, work: Coroutine[Any, Any, Any]) -> Any:
    """The result of `work`; None when the client left first. The request body must be read already."""
    task = asyncio.ensure_future(work)
    gone = asyncio.ensure_future(request.receive())  # the next message after the body is the disconnect
    try:
        done, _ = await asyncio.wait((task, gone), return_when=asyncio.FIRST_COMPLETED)
        return task.result() if task in done else None
    finally:
        with anyio.CancelScope(shield=True):
            gone.cancel()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, gone, return_exceptions=True)


class _Stream(StreamingResponse):
    """An answer passed on as it arrives; always closes the upstream call, also when the client disconnects."""

    def __init__(self, chunks: AsyncIterator[bytes], upstream: httpx.Response, watch: RouteWatch) -> None:
        super().__init__(chunks, upstream.status_code, _headers(upstream))
        self._upstream = upstream
        self._watch = watch

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.body_iterator.aclose()
                await self._watch.stop()
                await self._upstream.aclose()


def _headers(upstream: httpx.Response) -> dict[str, str]:
    return {name: upstream.headers[name] for name in KEPT_HEADERS if name in upstream.headers}


class FreeRouter:
    """The bridge's /freemodels routes."""

    def __init__(self, http: httpx.AsyncClient, poll_interval: float = 1) -> None:
        self._client = FreeRouterClient(http)
        self._poll_interval = poll_interval
        self.news = RouteNews(self._client)

    async def messages(self, request: Request) -> Response:
        return await self._relay(request, "/v1/messages")

    async def count_tokens(self, request: Request) -> Response:
        return await self._relay(request, "/v1/messages/count_tokens")

    async def _relay(self, request: Request, path: str) -> Response:
        body = await asyncio.to_thread(with_tier_model, await read_body(request, final=True))
        session = request.headers.get("x-claude-code-session-id", "")
        headers = {"content-type": "application/json", "accept-encoding": "identity", "user-agent": "claude-bridge"}
        watch = RouteWatch(None, self._poll_interval)
        if SESSION_ID.fullmatch(session):
            headers["x-claude-code-session-id"] = session
            if path == "/v1/messages":
                watch = await self.news.watch(session, self._poll_interval)
        upstream = None
        streaming = False  # then the response closes the upstream call and stops the watch
        try:
            upstream = await _unless_gone(request, self._client.post(path, body, headers))
            if upstream is None:
                return Response(status_code=499)
            if upstream.status_code == 200 and upstream.headers.get("content-type", "").startswith("text/event-stream"):
                streaming = True
                return _Stream(self._chunks(upstream, watch), upstream, watch)
            answer = await _unless_gone(request, self._whole(upstream))
            if answer is None:
                return Response(status_code=499)
            await watch.finish()
            return answer
        finally:
            if not streaming:
                with anyio.CancelScope(shield=True):
                    await watch.stop()
                    if upstream is not None:
                        await upstream.aclose()

    @staticmethod
    async def _whole(upstream: httpx.Response) -> Response:
        """A complete JSON answer, or FreeRouter's own error with its status and retry headers."""
        status = upstream.status_code
        if status in (401, 403):
            raise refused()
        try:
            content = await upstream.aread()
        except httpx.HTTPError:
            raise BridgeError(502, "The FreeRouter answer ended early.") from None
        try:
            answer = json.loads(content)
            message = answer["error"]["message"] if status != 200 else ""
        except (ValueError, KeyError, TypeError, RecursionError):
            raise BridgeError(502, f"FreeRouter answered HTTP {status} without a usable message.") from None
        if status != 200:
            log.warning("%s FreeRouter: %s", status, " ".join(str(message).split())[:300])
        return Response(content, status, _headers(upstream))

    @staticmethod
    async def _chunks(upstream: httpx.Response, watch: RouteWatch) -> AsyncIterator[bytes]:
        # The end of the message waits for the last look, so the web UI lists what answered in the turn it belongs to.
        held = b""
        try:
            async for chunk in upstream.aiter_bytes():
                if held:
                    yield held
                    held = b""
                if b"message_stop" in chunk:
                    held = chunk
                else:
                    yield chunk
        except httpx.HTTPError:
            if not held:
                error = BridgeError(502, "The connection to FreeRouter broke off.")
                log.warning("%s %s", error.status, error.message)
                yield f"event: error\ndata: {json.dumps(error.body())}\n\n".encode()
        await watch.finish()
        if held:
            yield held

    async def route_of(self, request: Request) -> Response:
        """The source and model last used by one Claude Code session (`?session=`), for the CLI band."""
        session = request.query_params.get("session", "")
        view = await self.news.view(session) if SESSION_ID.fullmatch(session) else NO_ROUTE
        return JSONResponse(view, headers=NO_STORE)

    async def models(self) -> list[dict]:
        """The tiers and named models, in FreeRouter's order. Raises BridgeError when it cannot be asked."""
        answer = await self._client.get("/v1/models", STATUS_TIMEOUT)
        try:
            rows = [{"id": row["id"], "label": row["display_name"], "available": row["available"] is True,
                     "tier": row.get("tier"), "group": row.get("group", 0), "pinned": row.get("pinned", False)}
                    for row in answer["data"]]
        except (KeyError, TypeError, AttributeError):
            raise BridgeError(502, "FreeRouter sent an unusable model list.") from None
        named = {row["id"]: row for row in rows}
        shown = dict(named)
        for tier, model in (await asyncio.to_thread(tier_overrides)).items():
            if tier in named:
                target = named.get(model, {"label": model, "available": False})
                shown[tier] = {**named[tier], "label": f"{named[tier]['label']} · {target['label']}",
                               "available": target["available"]}
        return [shown[row["id"]] for row in rows]

    async def ui_choices(self, request: Request) -> Response:
        models = await self.models()
        return JSONResponse({"models": models, "tiers": [row for row in models if row["id"] in TIER_IDS]},
                            headers=NO_STORE)
