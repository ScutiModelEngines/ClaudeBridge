"""Errors in the shape the Anthropic API returns them."""
from __future__ import annotations

TYPES = {400: "invalid_request_error", 401: "authentication_error", 403: "permission_error", 404: "not_found_error",
         413: "request_too_large", 429: "rate_limit_error", 503: "overloaded_error", 529: "overloaded_error"}
RATE_CODES = {"rate_limit_exceeded", "slow_down", "insufficient_quota", "usage_limit_reached"}


class BridgeError(Exception):
    """A failure that goes back to Claude Code."""

    def __init__(self, status: int, message: str, retry_after: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.retry_after = retry_after

    def body(self) -> dict:
        return {"type": "error", "error": {"type": TYPES.get(self.status, "api_error"), "message": self.message}}


def upstream_error(status: int, code: str, message: str, retry_after: str | None = None) -> BridgeError:
    """Translate a Codex failure. Claude Code compacts the chat only on the words "prompt is too long"."""
    if code == "context_length_exceeded" or "context window" in message.lower():
        return BridgeError(400, f"prompt is too long: {message}")
    if code in RATE_CODES:
        status = 429
    return BridgeError(status, message, retry_after if retry_after and retry_after.isdigit() else None)
