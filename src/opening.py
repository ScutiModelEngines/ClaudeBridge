"""Waits for a backend to start its answer."""
from __future__ import annotations

import asyncio
from typing import Any, Coroutine

import httpx


class Opening:
    """A `ResponsesClient.open` call in progress, so the caller can send pings while it waits."""

    def __init__(self, call: Coroutine[Any, Any, httpx.Response]) -> None:
        self.task = asyncio.ensure_future(call)

    async def wait(self, timeout: float) -> bool:
        """Wait up to `timeout` seconds. True when the call has ended."""
        done, _ = await asyncio.wait({self.task}, timeout=timeout)
        return bool(done)

    def response(self) -> httpx.Response:
        """The open response of an ended call; raises its failure."""
        return self.task.result()

    async def close(self) -> None:
        """Stop a call that still runs, and close the response it produced."""
        self.task.cancel()  # no effect on an ended call
        await asyncio.wait({self.task})
        if not self.task.cancelled() and not self.task.exception():
            await self.task.result().aclose()
