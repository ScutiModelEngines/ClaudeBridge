"""Feature 17b, backend side: the routes that serve side-by-side comparison.

`comparison_routes(manager)` builds the route object and is put together in `src/ui/api.py` beside the
others. Two answers the chat already holds need no provider call; two live arms are dispatched into
isolated, tool-free processes by `src/ui/sessions/comparison.py`. Each arm streams its own events over
SSE and can be stopped or retried on its own.
"""
from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.request_fields import json_body, text_field
from src.ui.routes.event_response import EventResponse
from src.ui.sessions.comparison import ComparisonError, ComparisonRunner

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager

_START_FIELDS = {"prompt", "destinations", "session_id"}
_ARM_FIELDS = {"arm_id"}
_EXISTING_FIELDS = {"session_id", "left_message_id", "right_message_id"}


class ComparisonRoutes:
    """Start, watch, stop and retry comparisons, and read two existing answers."""

    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager
        self.runner = ComparisonRunner(manager)

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/comparisons", self.start, methods=["POST"]),
            Route("/comparisons/preview", self.preview, methods=["POST"]),
            Route("/comparisons/existing", self.existing, methods=["POST"]),
            Route("/comparisons/{id}", self.get),
            Route("/comparisons/{id}/events", self.events),
            Route("/comparisons/{id}/stop", self.stop, methods=["POST"]),
            Route("/comparisons/{id}/retry", self.retry, methods=["POST"]),
            Route("/comparisons/{id}", self.close, methods=["DELETE"]),
        ]

    async def start(self, request: Request) -> Response:
        body = await json_body(request, _START_FIELDS)
        prompt = text_field("prompt", body.get("prompt"))
        destinations = body.get("destinations")
        if not isinstance(destinations, list):
            raise BridgeError(400, "destinations must be a list of a provider and a model each.")
        session_id = self._session_id(body.get("session_id"))
        try:
            comparison = await self.runner.start(session_id, prompt, destinations)
        except ComparisonError as error:
            raise BridgeError(400, str(error)) from None
        return JSONResponse(self.runner.view(comparison.id), status_code=201)

    async def preview(self, request: Request) -> Response:
        """The shared context, both destinations and the isolation of each, before anything is dispatched."""
        body = await json_body(request, {"prompt", "destinations"})
        prompt = text_field("prompt", body.get("prompt"))
        destinations = body.get("destinations")
        if not isinstance(destinations, list):
            raise BridgeError(400, "destinations must be a list of a provider and a model each.")
        try:
            return JSONResponse(await self.runner.preview(prompt, destinations))
        except ComparisonError as error:
            raise BridgeError(400, str(error)) from None

    async def existing(self, request: Request) -> Response:
        """Two answers this chat already holds: compared locally, with no provider call."""
        body = await json_body(request, _EXISTING_FIELDS)
        session_id = text_field("session_id", body.get("session_id"))
        if self._manager.get(session_id) is None:
            raise BridgeError(404, "Session not found.")
        left = text_field("left_message_id", body.get("left_message_id"))
        right = text_field("right_message_id", body.get("right_message_id"))
        try:
            view = await asyncio.to_thread(self.runner.existing, session_id, left, right)
        except ComparisonError as error:
            raise BridgeError(409, str(error)) from None
        return JSONResponse(view)

    async def get(self, request: Request) -> Response:
        try:
            return JSONResponse(self.runner.view(request.path_params["id"]))
        except KeyError:
            raise BridgeError(404, "That comparison is no longer open.") from None

    async def events(self, request: Request) -> Response:
        comparison_id = request.path_params["id"]
        last = self._cursor(request)
        try:
            queue = self.runner.subscribe(comparison_id, last)
        except KeyError:
            raise BridgeError(404, "That comparison is no longer open.") from None
        return EventResponse(self._stream(comparison_id, queue))

    async def _stream(self, comparison_id: str, queue: asyncio.Queue[dict | None]):
        try:
            while (event := await queue.get()) is not None:
                yield event
        finally:
            self.runner.unsubscribe(comparison_id, queue)

    async def stop(self, request: Request) -> Response:
        return await self._arm_call(request, self.runner.stop)

    async def retry(self, request: Request) -> Response:
        return await self._arm_call(request, self.runner.retry)

    async def close(self, request: Request) -> Response:
        await self.runner.close(request.path_params["id"])
        return Response(status_code=204)

    # -- field checks ---------------------------------------------------------

    def _session_id(self, value: object) -> str | None:
        """Optional: the chat the prompt came from, used only to label the comparison."""
        if value is None:
            return None
        session_id = text_field("session_id", value)
        if self._manager.get(session_id) is None:
            raise BridgeError(404, "Session not found.")
        return session_id

    def _cursor(self, request: Request) -> int | None:
        last = request.headers.get("last-event-id", request.query_params.get("last"))
        if last is None:
            return None
        if not re.fullmatch(r"[0-9]+", last):
            raise BridgeError(400, "The event cursor must be a non-negative integer.")
        return int(last)

    async def _arm_call(self, request: Request, work) -> Response:
        body = await json_body(request, _ARM_FIELDS)
        arm_id = text_field("arm_id", body.get("arm_id"))
        try:
            comparison = await work(request.path_params["id"], arm_id)
        except ComparisonError as error:
            raise BridgeError(409, str(error)) from None
        return JSONResponse(self.runner.view(comparison.id))


def comparison_routes(manager: SessionManager) -> list[BaseRoute]:
    """The comparison routes, for `UIApi.routes()` to put beside the others."""
    return ComparisonRoutes(manager).routes()
