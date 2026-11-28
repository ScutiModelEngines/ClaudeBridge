"""The ChatGPT plan use that the Codex backend reports in its response headers.

Only numbers parsed from the `x-codex-{primary,secondary}-*` headers leave this module, never header text.
"""
from __future__ import annotations

import math
from typing import Mapping

Window = dict[str, float | int | None]


def read_windows(headers: Mapping[str, str]) -> list[Window]:
    """One entry per limit window with usable figures: used_percent, window_minutes and resets_at (Unix, or None)."""
    windows: list[Window] = []
    for name in ("primary", "secondary"):
        try:
            used = float(headers[f"x-codex-{name}-used-percent"])
            minutes = int(headers[f"x-codex-{name}-window-minutes"])
        except (KeyError, ValueError):
            continue
        if minutes <= 0 or not math.isfinite(used):
            continue
        try:
            resets_at = int(headers[f"x-codex-{name}-reset-at"])
        except (KeyError, ValueError):
            resets_at = 0
        windows.append({"used_percent": used, "window_minutes": minutes,
                        "resets_at": resets_at if resets_at > 0 else None})
    return windows


def quota_note(headers: Mapping[str, str]) -> str:
    """For example "5 h limit 2% used, 7 d limit 33% used"; empty without usable numbers."""
    notes = []
    for window in read_windows(headers):
        minutes = window["window_minutes"]
        if minutes >= 1440:
            span = f"{minutes // 1440} d"
        else:
            span = f"{minutes // 60} h" if minutes >= 60 else f"{minutes} min"
        notes.append(f"{span} limit {window['used_percent']:g}% used")
    return ", ".join(notes)


class PlanUse:
    """The limit windows of the latest backend response that reported any."""

    def __init__(self) -> None:
        self.windows: list[Window] = []

    def update(self, headers: Mapping[str, str]) -> None:
        self.windows = read_windows(headers) or self.windows
