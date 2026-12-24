"""The header every changing call of the page carries."""
from __future__ import annotations

from starlette.responses import JSONResponse

from src.errors import BridgeError

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class RequireUIHeader:
    """Require a header that cross-origin HTML forms cannot set."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] in MUTATING_METHODS:
            if dict(scope["headers"]).get(b"x-bridge-ui") != b"1":
                error = BridgeError(403, "The X-Bridge-UI header is required.")
                await JSONResponse(error.body(), error.status)(scope, receive, send)
                return
        await self.app(scope, receive, send)
