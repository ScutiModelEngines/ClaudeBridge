"""What the bridge keeps about one web session; saved in the session index."""
from __future__ import annotations

from dataclasses import dataclass, field

from src.ui.session_policy import DEFAULT_COMPACT


@dataclass
class Session:
    id: str
    title: str
    cwd: str
    provider: str
    model: str
    effort: str
    permission_mode: str
    state: str
    created: float
    last_activity: float
    cost_usd: float
    claude_session_id: str | None
    auto: bool = False  # the Light tier picks the tier of each prompt
    auto_compact: int = DEFAULT_COMPACT
    project: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    checkpoint: dict = field(default_factory=dict)
    parent_id: str | None = None  # the session this one was forked from, for thread nesting
