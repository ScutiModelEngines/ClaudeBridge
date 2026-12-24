"""The lines of the bridge window: one per answer and one per failure."""
from __future__ import annotations

import logging

import httpx

from src.errors import BridgeError
from src.quota import quota_note

LOG_LIMIT = 300
log = logging.getLogger("uvicorn.error")  # shown in the bridge window


def log_failure(error: BridgeError) -> None:
    """One line per failure: status and message only, never headers, tokens or request bodies."""
    log.warning("%s %s", error.status, " ".join(error.message.split())[:LOG_LIMIT])


def log_success(message: dict, upstream: httpx.Response) -> None:
    """One line per answer: model, token counts and plan use."""
    usage = message["usage"]
    cached = usage.get("cache_read_input_tokens", 0)
    quota = quota_note(upstream.headers)
    log.info("%s in %s (cached %s) out %s%s", message["model"], usage["input_tokens"] + cached, cached,
             usage["output_tokens"], f" | {quota}" if quota else "")
