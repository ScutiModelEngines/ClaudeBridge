"""The web UI on the bridge: its page under /web and its calls under /web/api."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import BaseRoute, Mount, Route

from src.default_models import DEFAULT, offered
from src.ui.providers.provider_ids import FREEMODELS_BY_TIER, MODELS, PLAIN_MODELS
from src.ui.providers.provider_models import tier_models
from src.ui.routes.bridge_routes import BridgeRoutes
from src.ui.routes.changes_routes import changes_routes
from src.ui.routes.connection_routes import ConnectionRoutes
from src.ui.routes.comparison_routes import comparison_routes
from src.ui.routes.continuation_routes import continuation_routes
from src.ui.routes.file_routes import FileRoutes
from src.ui.routes.failover_routes import failover_routes
from src.ui.routes.profile_routes import profile_routes
from src.ui.routes.history_routes import HistoryRoutes
from src.ui.routes.provider_routes import ProviderRoutes
from src.ui.routes.sandbox_routes import sandbox_routes
from src.ui.routes.session_routes import SessionRoutes
from src.ui.routes.settings_routes import SettingsRoutes
from src.ui.routes.tool_routes import tool_routes
from src.ui.routes.turn_routes import TurnRoutes
from src.ui.routes.ui_header import RequireUIHeader
from src.ui.routes.web_files import NO_STORE, UIStaticFiles
from src.ui.routes.workflow_routes import WorkflowRoutes

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager
    from src.ui.store import Store


class UIApi:
    """One object per subject; this one only puts them together."""

    def __init__(self, manager: SessionManager, store: Store) -> None:
        self._manager = manager
        self.bridge = BridgeRoutes(manager)
        self.settings = SettingsRoutes(store)
        self.workflow = WorkflowRoutes(manager, store)
        self.sessions = SessionRoutes(manager, self.settings, self.workflow)
        self._groups = (self.sessions, self.workflow, TurnRoutes(manager), FileRoutes(manager), ProviderRoutes(),
                        ConnectionRoutes(), self.settings, HistoryRoutes(manager), self.bridge,
                        failover_routes(), continuation_routes(self._manager), comparison_routes(self._manager),
                        profile_routes(), changes_routes(manager))

    async def repair_models(self) -> None:
        """Sessions saved by an older version can hold a model id in place of its tier."""
        for session in self._manager.list():
            if session.provider == "freemodels":
                if session.model in FREEMODELS_BY_TIER:
                    session.model = FREEMODELS_BY_TIER[session.model]
                continue
            if session.model == DEFAULT:
                session.model = await asyncio.to_thread(offered, session.provider, session.model)
            if session.model not in (*MODELS, DEFAULT):
                tiers = await asyncio.to_thread(tier_models, session.provider)
                session.model = next((tier for tier in ("sonnet", *MODELS) if tiers.get(tier) == session.model), None) \
                    or next((tier for tier in PLAIN_MODELS if tier in session.model), "sonnet")

    def routes(self) -> list[BaseRoute]:
        routes: list[BaseRoute] = []
        for group in self._groups:
            if hasattr(group, "routes"):
                routes.extend(group.routes())
            else:
                routes.extend(group)
        routes.extend(tool_routes())
        routes.extend(sandbox_routes())
        return routes


def ui_routes(api: UIApi, web_dir: Path) -> list[BaseRoute]:
    static = UIStaticFiles(directory=web_dir, html=True, check_dir=False)

    async def index(request: Request) -> Response:
        target = "/web/" + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(target, status_code=307, headers=NO_STORE)

    return [
        Mount("/web/api", routes=api.routes(), middleware=[Middleware(RequireUIHeader)]),
        Route("/web", index),
        # The address of this UI while it stood beside the old one.
        Route("/web/next", index),
        Route("/web/next/", index),
        Mount("/web", app=static),
    ]
