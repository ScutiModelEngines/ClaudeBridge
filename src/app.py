"""HTTP routes: the Anthropic Messages API in front of the Codex backend (/v1) and the OpenAI API (/openai/v1)."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager, nullcontext
from functools import partial
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute, Route

from src.answer_log import log_failure
from src.auth import AuthStore
from src.errors import BridgeError
from src.freerouter import FreeRouter
from src.local_only import LocalOnly
from src.message_relay import MessageRelay
from src.openai_api import OpenAIClient, openai_tiers
from src.tiers import load_tiers
from src.tray import windows_tray
from src.upstream import CodexClient
from src.version import fingerprint, release_version


def build_app(auth_dir: Path, transport: httpx.AsyncBaseTransport | None = None, ping_interval: float = 15,
              ui: bool = True, web_dir: Path | None = None, *, tray_port: int | None = None,
              access: Middleware | None = None) -> Starlette:
    """Create the application. `transport` replaces the network in tests; `access` replaces
    the rule that only this machine may call (src/server/access.py)."""
    # The backend withholds response headers until the first output, so the read timeout is long.
    http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(30, read=600, write=60))
    codex = CodexClient(AuthStore(auth_dir, http), http)
    codex_relay = MessageRelay(codex, load_tiers, http, ping_interval)
    openai_relay = MessageRelay(OpenAIClient(http), openai_tiers, http, ping_interval)
    codex_relay.alternate = ("openai", openai_relay)
    openai_relay.alternate = ("codex", codex_relay)
    freemodels = FreeRouter(http)
    started = fingerprint()  # runs before the event loop serves requests
    release = release_version()

    async def health(request: Request) -> Response:
        # cli.bat reads "stale": the source files changed after this process started. "login": Codex can be used.
        # "pid": the web page tells a restarted bridge from the one it left.
        return JSONResponse({"status": "ok", "pid": os.getpid(), "stale": await asyncio.to_thread(fingerprint) != started,
                             "login": await asyncio.to_thread(codex.auth.logged_in)}, headers={"X-Bridge-Version": release})

    async def quota(request: Request) -> Response:
        # The provider-picker mod reads this. Empty until the backend has answered once.
        return JSONResponse({"windows": codex.plan.windows})

    async def failure(request: Request, error: BridgeError) -> Response:
        log_failure(error)
        headers = {"retry-after": error.retry_after} if error.retry_after else {}
        if error.final:
            headers["x-should-retry"] = "false"  # the Anthropic SDK obeys it
        return JSONResponse(error.body(), error.status, headers)

    routes: list[BaseRoute] = [Route("/v1/messages", codex_relay.messages, methods=["POST"]), Route("/health", health),
                               Route("/v1/messages/count_tokens", codex_relay.count_tokens, methods=["POST"]),
                               Route("/openai/v1/messages", openai_relay.messages, methods=["POST"]),
                               Route("/openai/v1/messages/count_tokens", openai_relay.count_tokens, methods=["POST"]),
                               Route("/freemodels/v1/messages", freemodels.messages, methods=["POST"]),
                               Route("/freemodels/v1/messages/count_tokens", freemodels.count_tokens,
                                     methods=["POST"]),
                               Route("/freemodels/route", freemodels.route_of),
                               Route("/quota", quota)]
    manager = None
    api = None
    if ui:
        from src.ui.api import UIApi, ui_routes
        from src.ui.conversations.transcript import saved_history
        from src.ui.past_turns import close_turns
        from src.ui.routes.tier_route import tier_route
        from src.ui.sessions.session_manager import SessionManager
        from src.ui.store import Store

        store = Store(auth_dir / "ui")
        manager = SessionManager(store, history=saved_history, write_titles=True)
        freemodels.news.listeners.append(manager.freemodels_route)
        manager.conversations.close_turns = partial(close_turns, freemodels.news.answers)
        api = UIApi(manager, store)
        if web_dir is None:
            web_dir = Path(__file__).parents[1] / "web"
        routes.append(tier_route(manager.tier_router))
        routes.append(Route("/web/api/freemodels/choices", freemodels.ui_choices))
        routes.extend(ui_routes(api, web_dir))

    @asynccontextmanager
    async def lifespan(app: Starlette):
        async with http:
            try:
                if manager is not None:
                    await manager.load()
                    if api is not None:
                        await api.repair_models()
                tray = windows_tray(tray_port, api.bridge.stop_soon) if tray_port is not None and api else nullcontext()
                async with tray:
                    yield
            finally:
                if manager is not None:
                    await manager.shutdown()

    app = Starlette(routes=routes,
                    middleware=[access or Middleware(LocalOnly)], exception_handlers={BridgeError: failure}, lifespan=lifespan)
    app.state.freemodels = freemodels
    return app
