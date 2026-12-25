"""The frames between the bridge and agent.py, which has its own copy of these numbers."""
from __future__ import annotations

import asyncio
import json
import struct

START, STDIN, HEAD, BODY, END = 1, 2, 3, 4, 5
OUT, EXIT, REQUEST, TRANSCRIPT, ERROR, DROP, ANSWER = 10, 11, 12, 13, 14, 15, 16
_HEADER = struct.Struct(">BII")
_LIMIT = 80 << 20


def pack(kind: int, payload: bytes = b"", channel: int = 0) -> bytes:
    return _HEADER.pack(kind, channel, len(payload)) + payload


async def read_frame(stream: asyncio.StreamReader) -> tuple[int, int, bytes] | None:
    """None at the end of the stream. The sandbox is not trusted: a ValueError refuses a frame that is too large."""
    try:
        kind, channel, length = _HEADER.unpack(await stream.readexactly(_HEADER.size))
        if length > _LIMIT:
            raise ValueError("Frame too large")
        return kind, channel, await stream.readexactly(length)
    except asyncio.IncompleteReadError:
        return None


def split(payload: bytes) -> tuple[dict, bytes]:
    """The JSON head and the data after it."""
    head, _, data = payload.partition(b"\n")
    value = json.loads(head)
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value, data
