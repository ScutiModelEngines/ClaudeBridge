"""Reads server-sent events."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, TypeVar

import httpx

Item = TypeVar("Item")


async def sse_events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """Yield the JSON object of each server-sent event."""
    buffer = b""
    data: list[bytes] = []
    async for chunk in response.aiter_bytes():
        # Split on newline only: httpx line splitting also breaks on U+2028, which JSON text may contain.
        *lines, buffer = (buffer + chunk).split(b"\n")
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                event = _decode(data)
                data = []
                if event:
                    yield event
    if buffer.startswith(b"data:"):
        data.append(buffer[5:].strip())
    if data and (event := _decode(data)):
        yield event


def _decode(data: list[bytes]) -> dict[str, Any] | None:
    try:
        value = json.loads(b"\n".join(data))
    except ValueError:  # includes "[DONE]"
        return None
    return value if isinstance(value, dict) else None


async def with_idle_ticks(source: AsyncIterator[Item], interval: float) -> AsyncIterator[Item | None]:
    """Pass items through and yield None after each `interval` seconds without one."""
    pending: asyncio.Future | None = None
    try:
        while True:
            pending = pending or asyncio.ensure_future(anext(source))
            ready, _ = await asyncio.wait({pending}, timeout=interval)
            if not ready:
                yield None
                continue
            finished, pending = pending, None
            try:
                yield finished.result()
            except StopAsyncIteration:
                return
    finally:
        if pending:
            pending.cancel()
            await asyncio.wait({pending})
