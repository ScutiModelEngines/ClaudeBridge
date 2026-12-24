"""A session's events as a server-sent event stream."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import anyio
from starlette.responses import StreamingResponse

from src.ui.routes.web_files import NO_STORE


class EventResponse(StreamingResponse):
    """Stop and close the event iterator when either side disconnects."""

    def __init__(self, events: AsyncIterator[dict]) -> None:
        self.events = events
        super().__init__(_event_frames(events), media_type="text/event-stream", headers=NO_STORE)

    async def __call__(self, scope, receive, send) -> None:
        try:
            async with anyio.create_task_group() as group:
                async def stream() -> None:
                    try:
                        await self.stream_response(send)
                    except OSError:
                        pass  # ASGI servers can report a closed connection while sending.
                    finally:
                        group.cancel_scope.cancel()

                group.start_soon(stream)
                await self.listen_for_disconnect(receive)
                group.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    close = getattr(self.events, "aclose", None)
                    if close is not None:
                        await close()


async def _event_frames(events: AsyncIterator[dict]) -> AsyncIterator[bytes]:
    loop = asyncio.get_running_loop()
    next_ping = loop.time() + 15
    pending = None
    try:
        while True:
            pending = pending or asyncio.ensure_future(anext(events))
            ready, _ = await asyncio.wait({pending}, timeout=max(0, next_ping - loop.time()))
            if loop.time() >= next_ping:
                next_ping = loop.time() + 15
                yield b": ping\n\n"
            if ready:
                finished, pending = pending, None
                try:
                    event = finished.result()
                except StopAsyncIteration:
                    return
                yield f"id: {event['seq']}\ndata: {json.dumps(event)}\n\n".encode()
    finally:
        if pending is not None:
            with anyio.CancelScope(shield=True):
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
