"""Passes the model requests of one sandbox session to this bridge, and nothing else."""
from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from src.ui.sandbox.frames import BODY, END, HEAD, pack, split

Send = Callable[[bytes], Awaitable[None]]
PATHS = {"/v1/messages", "/v1/messages/count_tokens"}
_KEPT = {"accept", "content-type", "user-agent", "x-app"}
_MOST_AT_ONCE = 32


def _refusal(status: int, message: str) -> tuple[dict, bytes]:
    body = {"type": "error", "error": {"type": "permission_error" if status == 403 else "api_error", "message": message}}
    return {"status": status, "headers": {"content-type": "application/json"}}, json.dumps(body).encode()


class ModelRelay:
    """`base` is the bridge address of the session's provider. The sandbox only ever learns the token of this session."""

    def __init__(self, base: str, send: Send, client: httpx.AsyncClient | None = None) -> None:
        self.token = secrets.token_urlsafe(32)
        self._base = base.rstrip("/")
        self._send = send
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30, read=660, write=60), trust_env=False)
        self._running: dict[int, asyncio.Task[None]] = {}

    def request(self, channel: int, payload: bytes) -> None:
        if channel in self._running:
            return
        task = asyncio.create_task(self._answer(channel, payload))
        self._running[channel] = task
        task.add_done_callback(lambda _: self._running.pop(channel, None))

    def drop(self, channel: int) -> None:
        if task := self._running.get(channel):
            task.cancel()

    async def close(self) -> None:
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self._client.aclose()

    def _check(self, payload: bytes) -> tuple[str, dict[str, str], bytes] | None:
        """The bridge address, headers and body of an allowed request."""
        try:
            head, body = split(payload)
            path, sent = head["path"], {str(name).lower(): str(value) for name, value in head["headers"].items()}
            url = urlsplit(path)
        except (ValueError, KeyError, TypeError, AttributeError):
            return None
        if (url.scheme or url.netloc or url.path not in PATHS
                or not secrets.compare_digest(sent.get("authorization", "").encode(), f"Bearer {self.token}".encode())):
            return None
        headers = {name: value for name, value in sent.items()
                   if name in _KEPT or name.startswith(("anthropic-", "x-claude-", "x-stainless-"))}
        return (f"{self._base}{url.path}" + (f"?{url.query}" if url.query else ""),
                {**headers, "authorization": "Bearer local", "accept-encoding": "identity"}, body)

    async def _answer(self, channel: int, payload: bytes) -> None:
        async def reply(head: dict, body: bytes) -> None:
            await self._send(pack(HEAD, json.dumps(head).encode(), channel) + pack(BODY, body, channel) + pack(END, b"", channel))

        allowed = self._check(payload)
        if allowed is None:
            return await reply(*_refusal(403, "This address is closed to the sandbox."))
        if len(self._running) > _MOST_AT_ONCE:
            return await reply(*_refusal(429, "Too many requests at once from this sandbox."))
        url, headers, body = allowed
        begun = False
        try:
            async with self._client.stream("POST", url, headers=headers, content=body) as response:
                kept = {name: value for name, value in response.headers.items()
                        if name in ("content-type", "retry-after", "x-should-retry", "request-id")
                        or name.startswith("anthropic-")}
                await self._send(pack(HEAD, json.dumps({"status": response.status_code, "headers": kept}).encode(), channel))
                begun = True
                async for piece in response.aiter_bytes():
                    await self._send(pack(BODY, piece, channel))
        except httpx.HTTPError:
            if not begun:
                return await reply(*_refusal(502, "ClaudeBridge did not answer."))
        await self._send(pack(END, b"", channel))
