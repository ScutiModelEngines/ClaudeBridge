"""The tier of a prompt, for Auto in a terminal session (the provider-picker mod)."""
from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from src.ui.request_fields import json_body, text_field
from src.ui.sessions.tier_router import TierRouter


def tier_route(router: TierRouter) -> Route:
    async def tier(request: Request) -> Response:
        body = await json_body(request, {"provider", "text"})
        provider, text = text_field("provider", body.get("provider")), text_field("text", body.get("text"))
        if await router.chosen() is None:
            return JSONResponse({"own": True})  # the session asks its own Light tier, without a new process
        return JSONResponse({"tier": await router.pick(provider, text)})

    return Route("/auto/tier", tier, methods=["POST"])
