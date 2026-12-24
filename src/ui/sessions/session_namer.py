"""Names a session from its first request, and keeps that name in its conversation."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from src.ui.conversations.conversation_files import save_title
from src.ui.sessions.active_session import ActiveSession
from src.ui.titles import TitleWriter, is_unnamed, short_title

_LOG = logging.getLogger(__name__)


class SessionNamer:
    def __init__(self, writer: TitleWriter | None, rename: Callable[..., Awaitable[object]]) -> None:
        self._writer = writer
        self._rename = rename

    def name(self, active: ActiveSession, request: str) -> None:
        """Name a session that has no name of its own: from the request at once, then from the Light tier."""
        session = active.session
        if not active.auto_title:
            if request.lstrip().startswith("/") or not is_unnamed(session.title, session.cwd):
                return
            active.auto_title = True
            active.title_source = request
            session.title = short_title(request) or session.title
        elif not active.title_source and not request.lstrip().startswith("/"):
            active.title_source = request
        self.write_title(active)

    def write_title(self, active: ActiveSession) -> None:
        if self._writer is None or not active.title_source or active.naming is not None or active.title_tries >= 2:
            return
        active.title_tries += 1

        async def write() -> None:
            try:
                title = await self._writer.write(active.session.provider, active.title_source)
                if title and active.auto_title:  # still unnamed: the user may have typed a name meanwhile
                    await self._rename(active.session.id, title=title)
            except (KeyError, OSError):
                pass  # closed meanwhile, or not saved: the short name stays
            finally:
                active.naming = None

        active.naming = asyncio.create_task(write())

    @staticmethod
    async def keep(active: ActiveSession) -> None:
        """Write the session's name into its conversation. Only after its process ended: both write to that file."""
        session = active.session
        if active.auto_title or is_unnamed(session.title, session.cwd) or session.claude_session_id == active.fork_of:
            return
        try:
            await asyncio.to_thread(save_title, session.claude_session_id, session.title)
        except OSError:
            _LOG.warning("title_not_saved %s", session.id)
