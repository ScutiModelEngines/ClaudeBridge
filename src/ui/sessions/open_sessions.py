"""The open sessions by id, and whether the bridge is still taking work."""
from __future__ import annotations

from src.ui.sessions.active_session import ActiveSession


class OpenSessions(dict[str, ActiveSession]):
    shutting_down = False

    def check_open(self, active: ActiveSession) -> None:
        if active.closed or self.shutting_down:
            raise KeyError(active.session.id)
