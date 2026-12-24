"""Local size estimate of a Codex request; the backend is not asked."""
from __future__ import annotations

from typing import Any

IMAGE_TOKENS = 1000  # rough local estimate; count_tokens does not call the backend
FILE_TOKENS = 2000


def estimate_tokens(payload: dict[str, Any]) -> int:
    text_chars = 0
    media_tokens = 0

    def visit(value: Any) -> None:
        nonlocal text_chars, media_tokens
        if isinstance(value, str):
            text_chars += len(value)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            kind = value.get("type")
            if kind == "input_image":
                media_tokens += IMAGE_TOKENS
            elif kind == "input_file":
                media_tokens += FILE_TOKENS
            else:
                for item in value.values():
                    visit(item)

    visit(payload.get("instructions") or "")
    visit(payload.get("tools") or [])
    visit(payload.get("input") or [])
    return max(1, text_chars // 4 + media_tokens)
