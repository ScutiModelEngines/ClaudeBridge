"""Carries the model's encrypted reasoning between turns inside a `redacted_thinking` block.

Claude Code keeps such a block and sends it back unchanged. Only the model that made the reasoning gets it again.
"""
from __future__ import annotations

from typing import Any

MARK = "ccb1:"  # blocks made by this bridge; the number is the format version
INCLUDE = "reasoning.encrypted_content"


def wrap(model: str, encrypted: str) -> dict[str, str]:
    """The Anthropic block for one Codex reasoning item."""
    return {"type": "redacted_thinking", "data": f"{MARK}{model}:{encrypted}"}


def unwrap(block: dict[str, Any], model: str) -> dict[str, Any] | None:
    """The Codex item for a block of this bridge and `model`; None for any other block."""
    prefix = f"{MARK}{model}:"
    data = block.get("data") or ""
    if not data.startswith(prefix):
        return None
    return {"type": "reasoning", "summary": [], "encrypted_content": data[len(prefix):]}


def drop_orphans(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove reasoning that no answer or tool call follows; the backend may refuse it."""
    kept: list[dict[str, Any]] = []  # built from the end
    for item in reversed(items):
        follower = kept[-1] if kept else {}
        if (item["type"] != "reasoning" or follower.get("type") in ("reasoning", "function_call")
                or follower.get("role") == "assistant"):
            kept.append(item)
    return kept[::-1]
