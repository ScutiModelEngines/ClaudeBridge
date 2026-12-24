"""Reads a request body, up to 64 MiB."""
from __future__ import annotations

import json

from starlette.requests import Request

from src.errors import BridgeError

MAX_BODY = 64 * 1024 * 1024


async def read_body(request: Request, *, final: bool = False) -> bytes:
    """`final` tells Claude Code not to send a body that is too large again."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise BridgeError(413, "The request body is larger than 64 MiB.", final=final)
    return bytes(body)


async def read_json(request: Request) -> object:
    body = await read_body(request)
    try:
        return json.loads(body)
    except ValueError as error:
        raise BridgeError(400, "The request body is not valid JSON.") from error
