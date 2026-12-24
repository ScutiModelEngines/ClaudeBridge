"""Saves a session in the index, and its shared state beside the conversation file."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path
from time import time
from typing import TYPE_CHECKING

from src.ui.conversations.conversation_files import conversation_path, conversation_state, mirror_conversation_state
from src.ui.session_policy import COMPACT_THRESHOLDS

if TYPE_CHECKING:
    from src.ui.sessions.active_session import ActiveSession
    from src.ui.sessions.session import Session
    from src.ui.store import Store


async def read_shared_state(session: Session) -> tuple[Path | None, float | None]:
    """Takes over what the conversation's sidecar says; returns the transcript and when it was last compacted."""
    transcript = await asyncio.to_thread(conversation_path, session.claude_session_id)
    shared = await asyncio.to_thread(conversation_state, transcript) if transcript else {}
    if shared.get("auto_compact") in COMPACT_THRESHOLDS:
        session.auto_compact = shared["auto_compact"]
    if isinstance(shared.get("checkpoint"), dict):
        session.checkpoint = shared["checkpoint"]
    if session.checkpoint.get("outcome") == "in_progress":
        session.checkpoint.update(at=time(), outcome="interrupted")
    return transcript, shared.get("compacted_at")


class SessionSaver:
    def __init__(self, store: Store) -> None:
        self._store = store

    async def save(self, active: ActiveSession) -> None:
        async with active.persistence:
            await self._store.save_session(asdict(active.session))
            if active.shared_transcript is not None:
                try:
                    await asyncio.to_thread(mirror_conversation_state, active.shared_transcript,
                                            dict(active.session.checkpoint), active.session.auto_compact, active.compacted_at)
                except OSError:
                    pass  # A local transcript may be unavailable; preserve the web session index.
