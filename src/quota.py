"""The ChatGPT plan use that the Codex backend reports in its response headers."""
from __future__ import annotations

from typing import Mapping


def quota_note(headers: Mapping[str, str]) -> str:
    """For example "5 h limit 2% used, 7 d limit 33% used"; empty without usable numbers.

    Only numbers parsed from these four headers leave this function, never header text.
    """
    notes = []
    for window in ("primary", "secondary"):
        try:
            used = float(headers[f"x-codex-{window}-used-percent"])
            minutes = int(headers[f"x-codex-{window}-window-minutes"])
        except (KeyError, ValueError):
            continue
        if minutes <= 0:
            continue
        if minutes >= 1440:
            span = f"{minutes // 1440} d"
        else:
            span = f"{minutes // 60} h" if minutes >= 60 else f"{minutes} min"
        notes.append(f"{span} limit {used:g}% used")
    return ", ".join(notes)
