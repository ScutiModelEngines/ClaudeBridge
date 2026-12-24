"""Which source and model answer a session's requests: asked of FreeRouter, and announced while a request runs."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

import httpx

from src.errors import BridgeError
from src.freemodels_choices import SESSION_ID
from src.freerouter_client import FreeRouterClient

MAX_SESSIONS = 256  # sessions whose last announced route is remembered
ROUTE_TIMEOUT = httpx.Timeout(2)
NO_ROUTE = {"route": None, "answered": []}
RouteListener = Callable[[str, dict], None]
log = logging.getLogger("uvicorn.error")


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


class RouteNews:
    """`listeners` get (Claude session id, route) for every new route."""

    def __init__(self, client: FreeRouterClient) -> None:
        self._client = client
        self._announced: dict[str, float] = {}  # per session: FreeRouter's time of the newest announced route
        self.listeners: list[RouteListener] = []

    async def watch(self, session: str, interval: float) -> RouteWatch:
        if not self.listeners:
            return RouteWatch(None, interval)
        if session not in self._announced:
            await self._skip_old(session)
        return RouteWatch(lambda: self._announce_new(session), interval)

    async def view(self, session: str) -> dict:
        """The session's route and answers; empty when FreeRouter does not say."""
        try:
            view = await self._client.get("/v1/route", ROUTE_TIMEOUT, {"session": session})
        except BridgeError:
            return NO_ROUTE
        if not isinstance(view, dict) or not isinstance(view.get("answered"), list):
            return NO_ROUTE
        route = view.get("route")
        return {"route": route if isinstance(route, dict) else None,
                "answered": [each for each in view["answered"] if isinstance(each, dict)]}

    async def answers(self, session: str) -> list[dict]:
        """What FreeRouter still remembers of a conversation's answers, oldest first."""
        return (await self.view(session))["answered"] if SESSION_ID.fullmatch(session) else []

    @staticmethod
    def _by_time(view: dict) -> list[tuple[float, dict]]:
        rows = [*view["answered"], *([view["route"]] if view["route"] else [])]
        return sorted(((row["at"], row) for row in rows if isinstance(row.get("at"), (int, float))),
                      key=lambda item: item[0])

    async def _skip_old(self, session: str) -> None:
        """Routes from before this bridge started are not news."""
        rows = self._by_time(await self.view(session))
        self._remember(session, rows[-1][0] if rows else 0)

    def _remember(self, session: str, moment: float) -> None:
        self._announced.pop(session, None)
        self._announced[session] = moment  # re-inserted, so the most recent session is evicted last
        while len(self._announced) > MAX_SESSIONS:
            self._announced.pop(next(iter(self._announced)))

    async def _announce_new(self, session: str) -> None:
        rows = self._by_time(await self.view(session))
        last = self._announced.get(session, 0)  # read after the wait: another request may have announced meanwhile
        for moment, route in rows:
            if moment <= last:
                continue
            for listener in self.listeners:
                try:
                    listener(session, route)
                except Exception:
                    log.debug("FreeRouter route listener failed", exc_info=True)
        if rows and rows[-1][0] > last:
            self._remember(session, rows[-1][0])
