"""FreeModels cooldown helpers: rate limit error, reset times and exhaustion detection."""
from __future__ import annotations

import math
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from src.errors import QUOTA_CODES, RATE_CODES, BridgeError
from src.freemodels_choices import LABELS

DEFAULT_COOLDOWN = 300.0
MAX_COOLDOWN = 7 * 24 * 3600.0
_DURATION_TOKEN = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)?")


def _reset_note(until: float) -> str:
    try:
        minutes = max(int(until - time.time()) // 60, 0)
        moment = datetime.fromtimestamp(until).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    return f" The limit resets {moment} (in {minutes // 60} h {minutes % 60} min)."


def _rate_error(router: str, until: float) -> BridgeError:
    label = LABELS.get(router, router)
    remaining = max(0, int(math.ceil(until - time.time())))
    error = BridgeError(429, f"{label} rate or usage limit exhausted; the request stopped without switching routes."
                             f"{_reset_note(until)}", retry_after=str(remaining), final=True)
    error.cooldown_until = until  # type: ignore[attr-defined]
    return error


def _duration_seconds(text: str) -> float | None:
    value = text.strip().lower()
    if not value:
        return None
    total = 0.0
    position = 0
    for match in _DURATION_TOKEN.finditer(value):
        if value[position:match.start()].strip():
            return None
        number = float(match.group(1))
        unit = match.group(2) or "s"
        total += number * {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}[unit]
        position = match.end()
    if value[position:].strip():
        return None
    return total


def _timestamp_value(value: object, now: float, *, seconds_field: bool) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            return None
        if not math.isfinite(number) or number < 0:
            return None
        if seconds_field:
            return now + number
        return number if number > 1_000_000_000 else now + number
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            number = float(raw)
        except ValueError:
            number = None
        if number is not None:
            return _timestamp_value(number, now, seconds_field=seconds_field)
        try:
            moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            seconds = _duration_seconds(raw)
            if seconds is None:
                return None
            return now + seconds
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        try:
            return moment.timestamp()
        except (ValueError, OverflowError, OSError):
            return None
    return None


def _header_until(headers: Any, now: float) -> list[float]:
    found: list[float] = []
    raw = headers.get("retry-after") if headers is not None else None
    if isinstance(raw, str) and raw.strip():
        seconds = _duration_seconds(raw)
        if seconds is not None and "/" not in raw:
            found.append(now + seconds)
        else:
            try:
                moment = parsedate_to_datetime(raw)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=timezone.utc)
                found.append(moment.timestamp())
            except (TypeError, ValueError, OverflowError, OSError):
                pass
    for name in ("x-ratelimit-reset", "ratelimit-reset", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        raw = headers.get(name) if headers is not None else None
        if not isinstance(raw, str) or not raw.strip():
            continue
        value = _timestamp_value(raw, now, seconds_field=False)
        if value is not None:
            found.append(value)
    return found


def _body_until(data: object, now: float) -> list[float]:
    found: list[float] = []
    if not isinstance(data, dict):
        return found
    nodes = [data]
    for key in ("error", "detail", "quota"):
        node = data.get(key)
        if isinstance(node, dict):
            nodes.append(node)
    reset_keys = {"resets_at", "reset_at", "resetsat", "resetat", "reset", "reset_time", "quota_reset",
                  "quota_reset_at", "quota_until"}
    retry_keys = {"retry_after", "retry_after_seconds", "retryafter", "retry_after_sec", "retry_after_ms"}
    for node in nodes:
        for key, value in node.items():
            if not isinstance(key, str):
                continue
            lowered = key.lower()
            if lowered in reset_keys:
                parsed = _timestamp_value(value, now, seconds_field=False)
                if parsed is not None:
                    found.append(parsed)
            elif lowered in retry_keys:
                parsed = _timestamp_value(value, now, seconds_field=True)
                if parsed is not None:
                    if lowered.endswith("_ms"):
                        parsed = now + (parsed - now) / 1000.0
                    found.append(parsed)
    return found


def _cooldown_until(headers: Any, data: object, now: float) -> float:
    candidates = _header_until(headers, now) + _body_until(data, now)
    valid = [value for value in candidates if now < value <= now + MAX_COOLDOWN]
    if valid:
        return max(valid)
    return now + DEFAULT_COOLDOWN


def _error_code_strings(data: object) -> list[str]:
    parts: list[str] = []
    if isinstance(data, dict):
        for node in (data, data.get("error"), data.get("detail")):
            if not isinstance(node, dict):
                continue
            for key in ("code", "type", "status", "error_code"):
                value = node.get(key)
                if isinstance(value, str):
                    parts.append(value)
                elif isinstance(value, (int, float)) and not isinstance(value, bool):
                    parts.append(str(value))
    return parts


def _is_exhaustion(status: int, data: object) -> bool:
    if status in (402, 429):
        return True
    markers = ("quota", "rate_limit", "rate limit", "ratelimit", "insufficient", "usage_limit",
               "limit_reached", "exhaust", "credit", "too many requests")
    for raw in _error_code_strings(data):
        lowered = raw.strip().lower()
        if (lowered in RATE_CODES or lowered in QUOTA_CODES or lowered in ("402", "429")
                or any(marker in lowered for marker in markers)):
            return True
    return False
