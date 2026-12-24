"""Serves the built web page."""
from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse, Response
from starlette.staticfiles import StaticFiles

NO_STORE = {"cache-control": "no-store"}


class UIStaticFiles(StaticFiles):
    async def check_config(self) -> None:
        """Allow the bridge to run before the web files are installed."""

    async def get_response(self, path: str, scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            response = PlainTextResponse("ClaudeBridge web UI file not found.", status_code=404)
        response.headers.update(NO_STORE)
        return response
