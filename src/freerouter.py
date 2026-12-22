"""Relay to FreeRouter, the separate service that routes over the free model providers.

Claude Code keeps talking to the bridge under /freemodels, so the client key stays out of its environment. Provider and
model ids keep the name FreeModels: saved conversations and mods hold them.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any

import anyio
import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from src.errors import BridgeError
from src.freemodels_choices import SESSION_ID, TIER_IDS
from src.mcp_servers.router_settings import Router, load

PROVIDER = "freemodels"  # its entry in routers.json
MAX_BODY = 64 * 1024 * 1024
MAX_SESSIONS = 256  # sessions whose last announced route is remembered
KEPT_HEADERS = ("content-type", "retry-after", "x-should-retry", "cache-control")
STATUS_TIMEOUT = httpx.Timeout(20, connect=5)
ROUTE_TIMEOUT = httpx.Timeout(2)
NO_STORE = {"cache-control": "no-store"}
NO_ROUTE = {"route": None, "answered": []}
RouteListener = Callable[[str, dict], None]
log = logging.getLogger("uvicorn.error")


def _saved_router() -> Router:
    """Blocking."""
    found = load(names=(PROVIDER,))
    if not found:
        raise BridgeError(503, "FreeRouter is not set up. Save its address and client key under Connections > FreeRouter.",
                          final=True)
    return found[0]


def _refused() -> BridgeError:
    # Not 401: Claude Code would ask the person to log in to Claude.
    return BridgeError(502, "FreeRouter refused the client key. Create one on its Keys page and save it under"
                            " Connections > FreeRouter.", final=True)


async def _read_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise BridgeError(413, "The request body is larger than 64 MiB.", final=True)
    return bytes(body)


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


class RouteWatch:
    """Announces the sources and models that work on one session's request, while it runs."""

    def __init__(self, look: Callable[[], Coroutine[Any, Any, None]] | None, interval: float) -> None:
        self._look = look
        self._task = asyncio.create_task(self._run(look, interval)) if look else None

    @staticmethod
    async def _run(look: Callable[[], Coroutine[Any, Any, None]], interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            await look()

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.wait({self._task})
            self._task = None

    async def finish(self) -> None:
        """Stop, after a last look: FreeRouter names what answered when its answer ends."""
        if self._task:
            await self.stop()
            await self._look()


class FreeRouter:
    """The bridge's /freemodels routes. `route_listeners` get (Claude session id, route) for every new route."""

    def __init__(self, http: httpx.AsyncClient, poll_interval: float = 1) -> None:
        self._http = http
        self._poll_interval = poll_interval
        self._announced: dict[str, float] = {}  # per session: FreeRouter's time of the newest announced route
        self.route_listeners: list[RouteListener] = []

    async def _send(self, request: httpx.Request, *, stream: bool = False) -> httpx.Response:
        try:
            return await self._http.send(request, stream=stream)
        except httpx.HTTPError:
            # Not final: Claude Code tries again, which bridges a restart of the service.
            raise BridgeError(502, f"FreeRouter does not answer at {request.url.host}:{request.url.port or 80}.") from None

    async def _get(self, path: str, timeout: httpx.Timeout, params: dict[str, str] | None = None) -> Any:
        router = await asyncio.to_thread(_saved_router)
        answer = await self._send(self._http.build_request(
            "GET", router.url + path, params=params, headers={"authorization": f"Bearer {router.key}"}, timeout=timeout))
        if answer.status_code in (401, 403):
            raise _refused()
        try:
            if answer.status_code != 200:
                raise ValueError
            return answer.json()
        except ValueError:
            raise BridgeError(502, f"FreeRouter answered HTTP {answer.status_code}.") from None

    # ----- Messages ---------------------------------------------------

    async def messages(self, request: Request) -> Response:
        return await self._relay(request, "/v1/messages")

    async def count_tokens(self, request: Request) -> Response:
        return await self._relay(request, "/v1/messages/count_tokens")

    async def _relay(self, request: Request, path: str) -> Response:
        body = await _read_body(request)
        router = await asyncio.to_thread(_saved_router)
        session = request.headers.get("x-claude-code-session-id", "")
        headers = {"content-type": "application/json", "accept-encoding": "identity", "user-agent": "claude-bridge",
                   "authorization": f"Bearer {router.key}"}
        look = None
        if SESSION_ID.fullmatch(session):
            headers["x-claude-code-session-id"] = session
            if path == "/v1/messages" and self.route_listeners:
                look = lambda: self._announce_new(session)  # noqa: E731
                if session not in self._announced:
                    await self._skip_old(session)
        watch = RouteWatch(look, self._poll_interval)
        upstream = None
        streaming = False  # then the response closes the upstream call and stops the watch
        try:
            upstream = await _unless_gone(request, self._send(
                self._http.build_request("POST", router.url + path, content=body, headers=headers), stream=True))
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
            raise _refused()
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

    # ----- Live route -------------------------------------------------

    async def _view(self, session: str) -> dict:
        """The session's route and answers; empty when FreeRouter does not say."""
        try:
            view = await self._get("/v1/route", ROUTE_TIMEOUT, {"session": session})
        except BridgeError:
            return NO_ROUTE
        if not isinstance(view, dict) or not isinstance(view.get("answered"), list):
            return NO_ROUTE
        route = view.get("route")
        return {"route": route if isinstance(route, dict) else None,
                "answered": [each for each in view["answered"] if isinstance(each, dict)]}

    async def answers(self, session: str) -> list[dict]:
        """What FreeRouter still remembers of a conversation's answers, oldest first."""
        return (await self._view(session))["answered"] if SESSION_ID.fullmatch(session) else []

    @staticmethod
    def _by_time(view: dict) -> list[tuple[float, dict]]:
        rows = [*view["answered"], *([view["route"]] if view["route"] else [])]
        return sorted(((row["at"], row) for row in rows if isinstance(row.get("at"), (int, float))),
                      key=lambda item: item[0])

    async def _skip_old(self, session: str) -> None:
        """Routes from before this bridge started are not news."""
        rows = self._by_time(await self._view(session))
        self._remember(session, rows[-1][0] if rows else 0)

    def _remember(self, session: str, moment: float) -> None:
        self._announced.pop(session, None)
        self._announced[session] = moment  # re-inserted, so the most recent session is evicted last
        while len(self._announced) > MAX_SESSIONS:
            self._announced.pop(next(iter(self._announced)))

    async def _announce_new(self, session: str) -> None:
        rows = self._by_time(await self._view(session))
        last = self._announced.get(session, 0)  # read after the wait: another request may have announced meanwhile
        for moment, route in rows:
            if moment <= last:
                continue
            for listener in self.route_listeners:
                try:
                    listener(session, route)
                except Exception:
                    log.debug("FreeRouter route listener failed", exc_info=True)
        if rows and rows[-1][0] > last:
            self._remember(session, rows[-1][0])

    async def route_of(self, request: Request) -> Response:
        """The source and model last used by one Claude Code session (`?session=`), for the CLI band."""
        session = request.query_params.get("session", "")
        view = await self._view(session) if SESSION_ID.fullmatch(session) else NO_ROUTE
        return JSONResponse(view, headers=NO_STORE)

    # ----- Choices ----------------------------------------------------

    async def models(self) -> list[dict]:
        """The tiers and named models, in FreeRouter's order. Raises BridgeError when it cannot be asked."""
        answer = await self._get("/v1/models", STATUS_TIMEOUT)
        try:
            return [{"id": row["id"], "label": row["display_name"], "available": row["available"] is True,
                     "tier": row.get("tier"), "group": row.get("group", 0), "pinned": row.get("pinned", False)}
                    for row in answer["data"]]
        except (KeyError, TypeError, AttributeError):
            raise BridgeError(502, "FreeRouter sent an unusable model list.") from None

    async def ui_choices(self, request: Request) -> Response:
        models = await self.models()
        return JSONResponse({"models": models, "tiers": [row for row in models if row["id"] in TIER_IDS]},
                            headers=NO_STORE)
