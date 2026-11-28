"""Errors in the shape the Anthropic API returns them."""
from __future__ import annotations

import time
from datetime import datetime

TYPES = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error", 404: "not_found_error",
         413: "request_too_large", 429: "rate_limit_error", 503: "overloaded_error", 529: "overloaded_error"}
RATE_CODES = {"rate_limit_exceeded", "slow_down"}  # worth a retry
QUOTA_CODES = {"usage_limit_reached", "usage_not_included", "insufficient_quota"}  # a retry cannot help


class BridgeError(Exception):
    """A failure that goes back to Claude Code. `final` tells Claude Code not to retry."""

    def __init__(self, status: int, message: str, retry_after: str | None = None, final: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.retry_after = retry_after
        self.final = final

    def body(self) -> dict:
        return {"type": "error", "error": {"type": TYPES.get(self.status, "api_error"), "message": self.message}}


def upstream_error(status: int, code: str, message: str, retry_after: str | None = None,
                   resets_at: object = None) -> BridgeError:
    """Translate a Codex failure. Claude Code compacts the chat only on the words "prompt is too long"."""
    if code == "context_length_exceeded" or "context window" in message.lower():
        return BridgeError(400, f"prompt is too long: {message}")
    if code in QUOTA_CODES:
        return BridgeError(429, message.rstrip(".") + _reset_note(resets_at), final=True)
    if code in RATE_CODES:
        status = 429
    return BridgeError(status, message, retry_after if retry_after and retry_after.isdigit() else None)


def _reset_note(resets_at: object) -> str:
    """When the plan limit resets, in local time; empty when the backend gave no usable Unix time."""
    try:
        minutes = max(int(resets_at - time.time()) // 60, 0)
        moment = datetime.fromtimestamp(resets_at).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    return f". The limit resets {moment} (in {minutes // 60} h {minutes % 60} min)."
