"""What the user says to a session: messages, permission answers, Stop, and going back to a request."""
from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.errors import BridgeError
from src.ui.request_fields import attachment_blocks, json_body, text_field
from src.ui.routes.manager_calls import manager_call, session_of

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager


def _message(body: dict) -> tuple[str, list[dict]]:
    text = text_field("text", body.get("text"))
    if not text.strip():
        raise BridgeError(400, "Expected non-empty message text.")
    return text, attachment_blocks(body.get("attachments", []))


class TurnRoutes:
    def __init__(self, manager: SessionManager) -> None:
        self._manager = manager

    def routes(self) -> list[BaseRoute]:
        return [
            Route("/sessions/{id}/message", self.message, methods=["POST"]),
            Route("/sessions/{id}/rewind", self.rewind, methods=["POST"]),
            Route("/sessions/{id}/edit", self.edit, methods=["POST"]),
            Route("/sessions/{id}/waiting/{item}", self.unqueue, methods=["DELETE"]),
            Route("/sessions/{id}/waiting/{item}/steer", self.steer, methods=["POST"]),
            Route("/sessions/{id}/stop", self.stop, methods=["POST"]),
            Route("/sessions/{id}/permission", self.permission, methods=["POST"]),
        ]

    async def message(self, request: Request) -> Response:
        session_id = session_of(self._manager, request).id
        body = await json_body(request, {"text", "attachments", "queue"})
        text, attachments = _message(body)
        queue = body.get("queue")
        if queue is not None and not isinstance(queue, bool):
            raise BridgeError(400, "queue must be true or false.")
        operation = (self._manager.turns.send(session_id, text, attachments) if queue is None
                     else self._manager.turns.add(session_id, text, attachments, queue))
        await manager_call(operation, conflict=True)
        return Response(status_code=204)

    async def unqueue(self, request: Request) -> Response:
        await manager_call(self._manager.turns.unqueue(session_of(self._manager, request).id, request.path_params["item"]), show_message=True)
        return Response(status_code=204)

    async def steer(self, request: Request) -> Response:
        await manager_call(self._manager.turns.steer(session_of(self._manager, request).id, request.path_params["item"]), show_message=True)
        return Response(status_code=204)

    async def rewind(self, request: Request) -> Response:
        session_id = session_of(self._manager, request).id
        body = await json_body(request, {"message_id"})
        message_id = text_field("message_id", body.get("message_id"))
        text = await manager_call(self._manager.rewinder.rewind(session_id, message_id), show_message=True)
        return JSONResponse({"text": text})

    async def edit(self, request: Request) -> Response:
        session_id = session_of(self._manager, request).id
        body = await json_body(request, {"message_id", "text", "attachments"})
        message_id = text_field("message_id", body.get("message_id"))
        text, attachments = _message(body)
        await manager_call(self._manager.rewinder.edit(session_id, message_id, text, attachments), show_message=True)
        return Response(status_code=204)

    async def stop(self, request: Request) -> Response:
        await manager_call(self._manager.turns.stop(session_of(self._manager, request).id))
        return Response(status_code=204)

    async def permission(self, request: Request) -> Response:
        session_id = session_of(self._manager, request).id
        body = await json_body(request, {"request_id", "behavior", "message", "apply_suggestion"})
        request_id = text_field("request_id", body.get("request_id"))
        behavior = text_field("behavior", body.get("behavior"))
        message = body.get("message")
        if message is not None:
            message = text_field("message", message)
        apply_suggestion = body.get("apply_suggestion", False)
        if not request_id.strip() or not isinstance(apply_suggestion, bool):
            raise BridgeError(400, "Expected a request ID and a boolean apply_suggestion flag.")
        await manager_call(self._manager.turns.answer(session_id, request_id, behavior, message, apply_suggestion))
        return Response(status_code=204)
