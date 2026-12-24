"""Keeps the bridge to this machine."""
from __future__ import annotations

from starlette.responses import JSONResponse

from src.errors import BridgeError

LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class LocalOnly:
    """Refuse foreign hosts and allow browser origins only for the same-origin UI."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            authority = headers.get(b"host", b"")
            host = authority.decode("latin-1").rsplit(":", 1)[0]
            same_origin_ui = scope["path"].startswith("/web") and headers.get(b"origin") == b"http://" + authority
            if host not in LOCAL_HOSTS or (b"origin" in headers and not same_origin_ui):
                error = BridgeError(403, "Only local, non-browser clients may use the bridge.")
                await JSONResponse(error.body(), 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)
