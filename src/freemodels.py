"""FreeModels: local Anthropic endpoint, Smart routing, and Learning (import + custom benchmark)."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import math
import os
import re
import secrets
import tempfile
import time
from collections import deque
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, AsyncIterator

import anyio
import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from src import freemodels_protocol as protocol
from src import freemodels_admin as admin
from src import freemodels_registry as registry_module
from src.errors import QUOTA_CODES, RATE_CODES, BridgeError
from src.freemodels_choices import (DEFAULT_PINNED, LABELS, STRATEGY_TEXT, TIER_RANK, catalog_name_choice, choice_label,
                                    choice_of_public, matches, order_by_strategy, order_models, public_id, row_choice,
                                    strategy_of)
from src.freemodels_pinned import PinnedModels
from src.mcp_servers import router_settings
from src.upstream import Opening, with_idle_ticks

TIERS = registry_module.TIERS

MAX_BODY = 64 * 1024 * 1024
PIN_TTL = 24 * 3600.0
PREVIEW_TTL = 120.0
MAX_PREVIEWS = 16
MAX_BENCH_ROUTES = 200
MAX_MAX_REQUESTS = 200
MAX_TIMEOUT = 600
MAX_ERROR_BYTES = 64 * 1024
DEFAULT_COOLDOWN = 300.0
MAX_COOLDOWN = 7 * 24 * 3600.0
BENCHMARK_PARALLEL = 4
MAX_PARALLEL = 16
BENCHMARK_ROUTE_RETRIES = 1
PROBE_TOOL = "freemodels_probe"
SMART_ROUTING_STRATEGY = [
    "Only qualified routes assigned to this tier are used; no paid fallback or different model.",
    "Verified-free routes rank ahead of assumed-free routes; assumed routes require the Smart opt-in.",
    STRATEGY_TEXT["balanced"],
    "Cooled or unavailable routes are skipped. Active tool turns stay pinned to their route.",
    "A limit or connection failure before the answer starts moves the request to the next route; when this tier "
    "has none left, the tiers above it follow.",
    "A route with a known first-token time gets three times that (10 to 30 s) to start before the next one is tried.",
]
SMART_NAMED_STRATEGY = [
    "Only exact routes for this named model are used across OmniRoute and FreeLLMAPI; no different release or tier is substituted.",
    "Verified-free routes rank ahead of assumed-free routes; assumed routes require the Smart opt-in.",
    "Within each pricing group, routes follow this model's own strategy (first line).",
    "Cooled or unavailable routes are skipped. Active tool turns stay pinned to their route.",
    "A limit or connection failure before the answer starts moves the request to the next route.",
    "A route with a known first-token time gets three times that (10 to 30 s) to start before the next one is tried.",
]

TRANSIENT_COOLDOWN = 60.0  # seconds a route rests after a dropped connection
ATTEMPT_TIMEOUT = 30.0  # seconds a route may take to start its answer while other routes are left
# Verified-free imports renew themselves; assumed-free ones (and ones whose price is no longer verified) do not.
EXPIRED_HINT = (" Tier assignments from the benchmark import have expired;"
                " import the benchmark CSV again in Connections > FreeModels > Benchmarks.")
MIN_ATTEMPT_TIMEOUT = 10.0  # floor of the timeout learned from a route's own first-token time
TEXT_ONLY_ATTEMPT_TIMEOUT = 120.0  # OpenCode sends the whole answer at once
RETRY_SOON = 30  # a limit that lifts within this many seconds is worth a client retry
FAILOVER_ROUTES = 16  # routes tried per request before the error reaches the client; limits fail fast, timeouts take 10-30 s
SESSION_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
SOURCE_LABELS = {"omniroute": "OmniRoute", "freellmapi": "FreeLLMAPI", "opencode": "OpenCode",
                 "freeclaudecode": "FreeClaudeCode", "openllm": "OpenLLM", "ninerouter": "9Router"}
MAX_ROUTE_SESSIONS = 256  # sessions whose current route is remembered in memory
MAX_ANSWERED = 200  # answered requests remembered per session, for the list at the end of a turn
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_COMBO = re.compile(r"^(?:combo/|auto$|auto/|auto:|default$)", re.I)
_DURATION_TOKEN = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)?")

log = logging.getLogger("uvicorn.error")


def _estimate_tokens(body: dict) -> int:
    """A rough prompt size: four characters a token, plus a flat amount for each image or document."""
    chars = 0
    media = 0

    def visit(value: Any) -> None:
        nonlocal chars, media
        if isinstance(value, str):
            chars += len(value)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            kind = value.get("type")
            if kind == "image":
                media += 1000
            elif kind == "document":
                media += 2000
            else:
                for item in value.values():
                    visit(item)

    visit(body.get("system"))
    visit(body.get("messages"))
    visit(body.get("tools"))
    return max(1, chars // 4 + media)


def _base_url(url: str) -> str:
    base = str(url).rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def _valid_token(value: object) -> bool:
    return isinstance(value, str) and bool(value) and not _CONTROL.search(value) and len(value) <= 1024


def _find_router(name: str) -> router_settings.Router | None:
    try:
        routers = router_settings.load(names=router_settings.SOURCES)
    except Exception:
        return None
    for entry in routers:
        if entry.name == name:
            return entry
    return None


def _elapsed_ms(started: float) -> float:
    return max(0.0, (time.monotonic() - started) * 1000.0)


MIN_SPEED_SPAN_MS = 500  # shorter streams (whole-part routes such as OpenCode) give no honest rate


def tokens_per_second(message: dict, first_ms: float | None, total_ms: float) -> float | None:
    """Output tokens over the time from first to last chunk; None without usage or a long enough stream."""
    tokens = (message.get("usage") or {}).get("output_tokens") or 0
    if first_ms is None or tokens <= 0 or total_ms - first_ms < MIN_SPEED_SPAN_MS:
        return None
    return round(tokens * 1000 / (total_ms - first_ms), 1)


def _frame(event: tuple[str, dict]) -> bytes:
    name, data = event
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


def _ping_frame() -> bytes:
    return _frame(("ping", {"type": "ping"}))


def _error_frame(error: BridgeError) -> bytes:
    return _frame(("error", error.body()))


def _event_frame(event: dict[str, Any]) -> bytes:
    kind = event.get("type")
    if kind == "error":
        return _frame(("error", event))
    return _frame((kind, event))


def _log_failure(error: BridgeError) -> None:
    log.warning("%s %s", error.status, " ".join(error.message.split())[:300])


def _log_success(message: dict[str, Any]) -> None:
    usage = message.get("usage") or {}
    log.info("%s in %s out %s", message.get("model"),
             usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0),
             usage.get("output_tokens", 0))


def _reset_note(until: float) -> str:
    try:
        minutes = max(int(until - time.time()) // 60, 0)
        moment = datetime.fromtimestamp(until).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    if until - time.time() <= RETRY_SOON:
        return f" The limit resets {moment} (in seconds)."
    return f" The limit resets {moment} (in {minutes // 60} h {minutes % 60} min)."


def _rate_error(router: str, until: float) -> BridgeError:
    label = LABELS.get(router, router)
    remaining = max(0, int(math.ceil(until - time.time())))
    error = BridgeError(429, f"{label} rate or usage limit exhausted; no other route was available."
                             f"{_reset_note(until)}", retry_after=str(remaining), final=remaining > RETRY_SOON)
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


def _parse_json(data: str | bytes) -> object:
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        return None


async def _chat_events(response: httpx.Response) -> AsyncIterator[dict]:
    """Read Chat Completions SSE. Stop at [DONE] even if the connection stays open."""
    buffer = b""
    data: list[bytes] = []
    async for chunk in response.aiter_bytes():
        *lines, buffer = (buffer + chunk).split(b"\n")
        for line in lines:
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                payload = b"\n".join(data)
                data.clear()
                if payload.strip() == b"[DONE]":
                    return
                event = _parse_json(payload)
                if isinstance(event, dict):
                    yield event
    if buffer.startswith(b"data:"):
        data.append(buffer[5:].strip())
    if data and isinstance(event := _parse_json(b"\n".join(data)), dict):
        yield event


async def _read_limited(response: httpx.Response, limit: int = MAX_ERROR_BYTES) -> str:
    chunks = bytearray()
    try:
        async for chunk in response.aiter_bytes():
            chunks += chunk[:limit - len(chunks)]
            if len(chunks) >= limit:
                break
    except httpx.HTTPError:
        pass
    return chunks.decode("utf-8", errors="replace")


async def _read_json(request: Request) -> object:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise BridgeError(413, "The request body is larger than 64 MiB.")
    try:
        return json.loads(body)
    except RecursionError:
        raise BridgeError(400, "The request body is nested too deeply.") from None
    except ValueError as error:
        raise BridgeError(400, "The request body is not valid JSON.") from error


async def _body(request: Request, allowed: set[str], required: set[str] | None = None) -> dict:
    data = await _read_json(request)
    if not isinstance(data, dict):
        raise BridgeError(400, "The request body must be a JSON object.")
    if set(data) - allowed:
        raise BridgeError(400, "The request body has unsupported fields.")
    if required and required - set(data):
        raise BridgeError(400, f"Missing required fields: {', '.join(sorted(required - set(data)))}.")
    return data


def _require_ui(request: Request) -> None:
    if request.headers.get("x-bridge-ui") != "1":
        raise BridgeError(403, "The X-Bridge-UI header is required.")


def _scope(request: Request) -> str:
    session = request.headers.get("x-claude-code-session-id", "")
    return session if SESSION_ID.fullmatch(session) else ""


def _tool_ids(body: dict) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    messages = body.get("messages")
    if not isinstance(messages, list):
        return ids
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            value = block.get("id") if kind == "tool_use" else block.get("tool_use_id") if kind == "tool_result" else None
            if isinstance(value, str) and value and value not in seen:
                seen.add(value)
                ids.append(value)
    return ids


def _new_public_id() -> str:
    return "toolu_fm_" + secrets.token_hex(12)


class PinStore:
    """Opaque tool-id bindings: public id -> upstream tool id, route and expiry. Never tool data."""

    def __init__(self, data_dir: Path) -> None:
        self._dir = Path(data_dir)
        self._path = self._dir / "freemodels_pins.json"
        self._lock = asyncio.Lock()

    def _read_sync(self, now: float) -> dict:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"version": 1, "bindings": {}}
        if not isinstance(raw, dict) or not isinstance(raw.get("bindings"), dict):
            return {"version": 1, "bindings": {}}
        cleaned: dict[str, dict] = {}
        for scope, items in raw["bindings"].items():
            if not isinstance(scope, str) or not isinstance(items, dict):
                continue
            bucket: dict[str, dict] = {}
            for public_id, item in items.items():
                if not isinstance(public_id, str) or not isinstance(item, dict):
                    continue
                route = item.get("route")
                expires = item.get("expires")
                upstream_tool_id = item.get("upstream_tool_id")
                fingerprint = item.get("connection_fingerprint")
                if (not isinstance(route, dict) or not _valid_token(upstream_tool_id)
                        or not _valid_token(fingerprint)
                        or not isinstance(expires, (int, float)) or isinstance(expires, bool)
                        or not math.isfinite(float(expires)) or float(expires) <= now):
                    continue
                router, model_id, upstream_id = route.get("router"), route.get("model_id"), route.get("upstream_id")
                if not (isinstance(router, str) and router in router_settings.SOURCES
                        and _valid_token(model_id) and _valid_token(upstream_id)):
                    continue
                bucket[public_id] = {
                    "upstream_tool_id": upstream_tool_id,
                    "route": {"router": router, "model_id": model_id, "upstream_id": upstream_id},
                    "connection_fingerprint": fingerprint,
                    "expires": float(expires),
                }
            if bucket:
                cleaned[scope] = bucket
        return {"version": 1, "bindings": cleaned}

    def _write_sync(self, data: dict) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self._dir, prefix=self._path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, separators=(",", ":"))
            os.replace(name, self._path)
        except BaseException:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise

    async def get_many(self, scope: str, ids: list[str]) -> dict[str, dict]:
        if not ids:
            return {}
        now = time.time()
        async with self._lock:
            data = await asyncio.to_thread(self._read_sync, now)
        bucket = data["bindings"].get(scope)
        if not isinstance(bucket, dict):
            return {}
        return {item_id: bucket[item_id] for item_id in ids if item_id in bucket}

    async def put(self, scope: str, evidence: registry_module.RouteEvidence,
                  items: list[tuple[str, str]], expires: float) -> None:
        if not items:
            return
        route = evidence.key
        now = time.time()
        async with self._lock:
            data = await asyncio.to_thread(self._read_sync, now)
            bucket = data["bindings"].setdefault(scope, {})
            for public_id, upstream_tool_id in items:
                bucket[public_id] = {
                    "upstream_tool_id": upstream_tool_id,
                    "route": {"router": route.router, "model_id": route.model_id, "upstream_id": route.upstream_id},
                    "connection_fingerprint": evidence.connection_fingerprint,
                    "expires": float(expires),
                }
            await anyio.to_thread.run_sync(self._write_sync, data)


class _FreeModelsStream(StreamingResponse):
    """An event stream that always closes the upstream response, also on client disconnect."""

    def __init__(self, frames: AsyncIterator[bytes], opening: Opening) -> None:
        super().__init__(frames, media_type="text/event-stream",
                         headers={"cache-control": "no-cache", "x-should-retry": "false"})
        self.opening = opening

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    await self.opening.close()


@dataclass
class _BenchmarkRun:
    id: str
    routes: list[registry_module.RouteEvidence]
    max_requests: int
    timeout_seconds: int
    parallel: int = BENCHMARK_PARALLEL
    allow_assumed_smart: bool = False
    full_sweep: bool = False
    resume_at: float | None = None
    state: str = "running"
    attempted: int = 0
    results: list[dict] = field(default_factory=list)
    task: asyncio.Task | None = None
    cancelled: bool = False

    def snapshot(self) -> dict:
        return {"id": self.id, "state": self.state, "attempted": self.attempted,
                "max_requests": self.max_requests, "planned_routes": len(self.routes),
                "parallel": self.parallel,
                "resume_at": self.resume_at, "results": [dict(item) for item in self.results]}

    def request_cancel(self) -> None:
        if self.state != "running":
            return
        self.cancelled = True
        self.state = "cancelled"
        if self.task is not None:
            self.task.cancel()


class FreeModels:
    """Shared FreeModels service: Smart serving and Learning over one Registry and one HTTP client."""

    def __init__(self, auth_dir: Path, *, transport: httpx.AsyncBaseTransport | None = None,
                 ping_interval: float = 15.0) -> None:
        data_dir = Path(auth_dir) / "freemodels"
        self.registry = registry_module.Registry(data_dir, transport)
        self.pins = PinStore(data_dir)
        self.pinned = PinnedModels(data_dir)
        self._http = httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(30, read=600, write=60),
                                       follow_redirects=False, trust_env=False)
        self._ping_interval = max(float(ping_interval), 0.01)
        self._previews: dict[str, dict] = {}
        self._runs: dict[str, _BenchmarkRun] = {}
        # Which source and model answers each Claude Code session right now; the web UI and the CLI band show it.
        self._routes: dict[str, dict] = {}
        self._answered: dict[str, deque] = {}  # per session: the routes whose answers arrived, newest last
        self.route_listeners: list[Any] = []

    # ----- tiers -------------------------------------------------------

    @staticmethod
    def _tiers_from_rows(rows: list[dict]) -> list[dict]:
        return [{"id": registry_module.public_model_id(tier), "label": LABELS[tier],
                 "available": any(row.get("smart_eligible") and row.get("tier") == tier for row in rows)}
                for tier in TIERS]

    @staticmethod
    def _models_from_rows(rows: list[dict], pinned: list[str] | None = None) -> list[dict]:
        """Tiers, then every named model found in the catalog or pinned; ordered for the picker."""
        pinned = set(DEFAULT_PINNED if pinned is None else pinned)
        found: dict[str, dict] = {}
        for row in rows:
            choice = row_choice(row["model_id"], row.get("catalog_name"))
            if choice is None or choice in TIERS:
                continue
            item = found.setdefault(choice, {"available": False, "tier": None})
            if row["smart_eligible"] and matches(choice, row["router"], row["model_id"], row["tier"],
                                                 allow_flat=row.get("imported", False),
                                                 catalog_name=row.get("catalog_name")):
                item["available"] = True
            if TIER_RANK.get(row.get("tier"), 4) < TIER_RANK.get(item["tier"], 4):
                item["tier"] = row.get("tier")
        for choice in pinned:
            found.setdefault(choice, {"available": False, "tier": None})
        models = [{"id": public_id(tier), "label": LABELS[tier], "tier": tier, "pinned": False, "group": 0,
                   "available": any(row.get("smart_eligible") and row.get("tier") == tier for row in rows)}
                  for tier in TIERS]
        models += [{"id": public_id(choice), "label": choice_label(choice), "tier": item["tier"],
                    "pinned": choice in pinned, "group": 1 if choice in pinned else 2,
                    "available": item["available"]} for choice, item in found.items()]
        return order_models(models)

    async def choices(self) -> dict:
        rows = await self.registry.list_candidates(cached=True)
        return {"models": self._models_from_rows(rows, await self.pinned.get()),
                "tiers": self._tiers_from_rows(rows)}

    async def tiers(self) -> list[dict]:
        return (await self.choices())["tiers"]

    async def models(self) -> list[dict]:
        return (await self.choices())["models"]

    # ----- Anthropic endpoint -----------------------------------------

    @staticmethod
    def _tier_from_model(model: object) -> str | None:
        return choice_of_public(model)

    async def count_tokens(self, request: Request) -> Response:
        body = await _read_json(request)
        if not isinstance(body, dict) or self._tier_from_model(body.get("model")) is None:
            raise BridgeError(400, "Unknown FreeModels selection.", final=True)
        return JSONResponse({"input_tokens": _estimate_tokens(body)})

    async def messages(self, request: Request) -> Response:
        try:
            body = await _read_json(request)
        except BridgeError as error:
            error.final = True
            raise
        if not isinstance(body, dict):
            raise BridgeError(400, "The request body must be a JSON object.", final=True)
        tier = self._tier_from_model(body.get("model"))
        if tier is None:
            raise BridgeError(400, "Unknown FreeModels selection.", final=True)
        public_model = body["model"]
        scope = _scope(request)
        trailing: list[str] = []
        messages = body.get("messages")
        try:
            if isinstance(messages, list):
                for message in reversed(messages):
                    if not isinstance(message, dict) or message.get("role") != "user":
                        break
                    trailing.extend(protocol.trailing_tool_results({"messages": [message]}))
        except BridgeError:
            raise BridgeError(400, "Malformed tool result.", final=True) from None
        needed = _tool_ids(body)
        records = await self.pins.get_many(scope, needed)
        if any(item_id not in records for item_id in needed):
            raise BridgeError(400, "A tool call pin could not be recovered for this conversation.", final=True)
        pinned_to = None
        if trailing:
            pin = records[trailing[0]]
            route = registry_module.RouteKey(**pin["route"])
            fingerprint = pin["connection_fingerprint"]
            if any(records[item_id]["route"] != pin["route"]
                   or records[item_id]["connection_fingerprint"] != fingerprint for item_id in trailing[1:]):
                raise BridgeError(400, "The tool results belong to different pinned routes.", final=True)
            pinned_to = (route, fingerprint)
        eligible = await self.registry.eligible(tier)
        # A smart tier with nothing left to try moves up: the routes of the tiers above it follow its own.
        tiers = (tier,)
        if tier in TIERS:
            tiers = TIERS[TIERS.index(tier):]
            for higher in tiers[1:]:
                eligible.extend(await self.registry.eligible(higher))
        # Routes known to have rejected a prompt this size go last, so a big request meets a larger window first.
        size = _estimate_tokens(body)
        try:
            limits = await self.registry.window_limits()
        except Exception:
            limits = {}
        eligible.sort(key=lambda item: limits.get(self.registry._window_name(item.key), size + 1) <= size)
        # The pinned route goes first; when it is cooled or no longer eligible the turn moves to the next route.
        if pinned_to is not None:
            eligible.sort(key=lambda item: not (item.key == pinned_to[0]
                                                and item.connection_fingerprint == pinned_to[1]))
        if not eligible:
            message = f"The {choice_label(tier)} FreeModels tier is unavailable; no eligible route was found."
            if any(row["assignment_expired"] for row in await self.registry.list_candidates(cached=True)):
                message += EXPIRED_HINT
            raise BridgeError(503, message, final=True)
        evidence = eligible[0]
        alternates = eligible[1:FAILOVER_ROUTES]
        spill = tiers
        window = size
        mapping = {item_id: record["upstream_tool_id"] for item_id, record in records.items()}
        try:
            payload = protocol.to_chat(body, model_id=evidence.key.model_id, upstream_tool_ids=mapping)
        except BridgeError:
            raise BridgeError(400, "The FreeModels request contains unsupported or malformed messages or tools.",
                              final=True) from None
        started = time.monotonic()
        candidates = [evidence, *alternates]
        chosen = [evidence]

        def build(item: registry_module.RouteEvidence) -> dict:
            try:
                return protocol.to_chat(body, model_id=item.key.model_id, upstream_tool_ids=mapping)
            except BridgeError:
                raise BridgeError(400, "The FreeModels request contains unsupported or malformed messages or tools.",
                                  final=True) from None

        if body.get("stream") is True:
            pending: list[tuple[str, str]] = []

            def new_tool_id(upstream_id: str) -> str:
                public_id = _new_public_id()
                pending.append((public_id, upstream_id))
                return public_id

            translator = protocol.ChatStream(public_model, new_tool_id=new_tool_id)
            opening = Opening(self._open_message(candidates, build, started, chosen, payload, spill, window, scope))
            try:
                if await opening.wait(self._ping_interval):
                    opening.response()  # raises a failure that arrived before streaming started
                frames = self._frames(translator, opening, chosen, scope, pending, started)
                return _FreeModelsStream(frames, opening)
            except BaseException:
                with anyio.CancelScope(shield=True):
                    await opening.close()
                raise
        work = asyncio.create_task(self._collect(candidates, build, payload, chosen, public_model, scope, started, spill, window))
        # The request body is consumed, so the next ASGI receive is a disconnect.
        disconnect = asyncio.create_task(request.receive())
        try:
            done, _ = await asyncio.wait((work, disconnect), return_when=asyncio.FIRST_COMPLETED)
            return work.result() if work in done else Response(status_code=499)
        finally:
            with anyio.CancelScope(shield=True):
                work.cancel()
                disconnect.cancel()
                await asyncio.gather(work, disconnect, return_exceptions=True)

    async def _frames(self, translator: protocol.ChatStream, opening: Opening,
                      chosen: list[registry_module.RouteEvidence],
                      scope: str, pending: list[tuple[str, str]], started: float) -> AsyncIterator[bytes]:
        message = {**translator.message, "content": []}
        translator._started = True  # ChatStream has no public start; avoids a duplicate message_start
        yield _frame(("message_start", {"type": "message_start", "message": message}))
        while not await opening.wait(self._ping_interval):
            yield _ping_frame()
        try:
            upstream = opening.response()
        except BridgeError as error:
            _log_failure(error)
            yield _error_frame(error)
            return
        evidence = chosen[0]
        route = evidence.key
        first_ms: float | None = None
        try:
            async with (aclosing(upstream), aclosing(_chat_events(upstream)) as chunks,
                        aclosing(with_idle_ticks(chunks, self._ping_interval)) as events):
                async for chunk in events:
                    if chunk is None:
                        yield _ping_frame()
                        continue
                    if first_ms is None:
                        first_ms = _elapsed_ms(started)
                    try:
                        out = translator.feed(chunk)
                    except BridgeError as error:
                        raise self._stream_error(route, error, chunk, upstream.headers) from None
                    if pending:
                        try:
                            await self.pins.put(scope, evidence, pending, time.time() + PIN_TTL)
                        except Exception:
                            raise BridgeError(503, "The tool call binding could not be saved.", final=True) from None
                        pending.clear()
                    for event in out:
                        yield _event_frame(event)
            for event in translator.finish():
                yield _event_frame(event)
        except (BridgeError, httpx.HTTPError) as error:
            failure = error if isinstance(error, BridgeError) else BridgeError(
                502, f"The {route.router} stream ended early.")
            if getattr(failure, "cooldown_until", None) is not None:
                await self._record_limit(route, failure)
            else:
                await self._safe_record_chat(route, False, first_ms, _elapsed_ms(started))
            _log_failure(failure)
            yield _error_frame(failure)
            return
        total_ms = _elapsed_ms(started)
        await self._safe_record_chat(route, True, first_ms, total_ms)
        self._note_route(scope, route, answered=True, speed=tokens_per_second(translator.message, first_ms, total_ms))
        _log_success(translator.message)

    async def _collect(self, candidates: list[registry_module.RouteEvidence], build: Any, payload: dict,
                       chosen: list[registry_module.RouteEvidence], public_model: str,
                       scope: str, started: float, tiers: tuple[str, ...] = (), window: int = 0) -> Response:
        pending: list[tuple[str, str]] = []

        def new_tool_id(upstream_id: str) -> str:
            public_id = _new_public_id()
            pending.append((public_id, upstream_id))
            return public_id

        translator = protocol.ChatStream(public_model, new_tool_id=new_tool_id)
        response = await self._open_message(candidates, build, started, chosen, payload, tiers, window, scope)
        evidence = chosen[0]
        route = evidence.key
        first_ms: float | None = None
        try:
            try:
                async with aclosing(_chat_events(response)) as events:
                    async for chunk in events:
                        if first_ms is None:
                            first_ms = _elapsed_ms(started)
                        try:
                            translator.feed(chunk)
                        except BridgeError as error:
                            raise self._stream_error(route, error, chunk, response.headers) from None
                translator.finish()
                result = translator.result()
            finally:
                with anyio.CancelScope(shield=True):
                    await response.aclose()
        except (BridgeError, httpx.HTTPError) as error:
            failure = error if isinstance(error, BridgeError) else BridgeError(
                502, f"The {route.router} stream ended early.")
            if getattr(failure, "cooldown_until", None) is not None:
                await self._record_limit(route, failure)
            else:
                await self._safe_record_chat(route, False, first_ms, _elapsed_ms(started))
            raise failure from None
        try:
            await self.pins.put(scope, evidence, pending, time.time() + PIN_TTL)
        except Exception:
            raise BridgeError(503, "The tool call binding could not be saved.", final=True) from None
        total_ms = _elapsed_ms(started)
        await self._safe_record_chat(route, True, first_ms, total_ms)
        self._note_route(scope, route, answered=True, speed=tokens_per_second(result, first_ms, total_ms))
        _log_success(result)
        return JSONResponse(result)

    def _stream_error(self, route: registry_module.RouteKey, error: BridgeError,
                      chunk: dict, headers: httpx.Headers) -> BridgeError:
        if _is_exhaustion(error.status, chunk):
            return _rate_error(route.router, _cooldown_until(headers, chunk, time.time()))
        return error

    async def _record_limit(self, route: registry_module.RouteKey, error: BridgeError) -> None:
        until = getattr(error, "cooldown_until", None)
        if until is not None:
            await self._apply_cooldown(route, until)

    async def _apply_cooldown(self, route: registry_module.RouteKey, until: float) -> None:
        try:
            await self.registry.cooldown(route, until=until)
        except (OSError, ValueError):
            pass

    async def _safe_record_chat(self, route: registry_module.RouteKey, passed: bool,
                                first_ms: float | None, total_ms: float | None) -> None:
        try:
            await self.registry.record_chat(route, passed=passed, first_ms=first_ms, total_ms=total_ms)
        except Exception:
            pass

    async def _note_window(self, route: registry_module.RouteKey, tokens: int, *, fits: bool) -> None:
        try:
            await self.registry.note_window(route, tokens, fits=fits)
        except (OSError, ValueError):
            pass

    async def _learn_window(self, evidence: registry_module.RouteEvidence, window: int,
                            response: httpx.Response) -> httpx.Response:
        if window:
            await self._note_window(evidence.key, window, fits=True)
        return response

    async def _record_failure(self, route: registry_module.RouteKey, error: BridgeError,
                              started: float | None) -> None:
        """A limit or a dropped connection only rests the route for a while; failing the evidence would keep it out of
        every tier until a later probe passes. Refused credentials do fail it."""
        if getattr(error, "cooldown_until", None) is not None:
            await self._record_limit(route, error)
        elif error.status == 502 or (getattr(error, "route_rejected", False)
                                     and not getattr(error, "context_limit", False)):
            await self._apply_cooldown(route, time.time() + TRANSIENT_COOLDOWN)
        elif error.status in (401, 403):
            await self._safe_record_chat(route, False, None, _elapsed_ms(started) if started is not None else None)

    async def _open_message(self, candidates: list[registry_module.RouteEvidence], build: Any, started: float,
                            chosen: list[registry_module.RouteEvidence], first_payload: dict,
                            tiers: tuple[str, ...] = (), window: int = 0, scope: str = "") -> httpx.Response:
        """Open the first route that answers; a limit or connection failure moves on to the next live route."""
        remaining = list(candidates)
        first = True
        while remaining:
            evidence = remaining.pop(0)
            chosen[0] = evidence
            self.registry.note_pick(evidence.key)
            self._note_route(scope, evidence.key)
            try:
                work = self._open_chat(evidence, first_payload if first else build(evidence))
                if not remaining:  # the last route gets all the time it needs
                    return await self._learn_window(evidence, window, await work)
                limit = self._attempt_limit(evidence.key)
                try:
                    return await self._learn_window(evidence, window, await asyncio.wait_for(work, limit))
                except asyncio.TimeoutError:
                    raise BridgeError(502, f"The {evidence.key.router} route did not answer in {int(limit)} s.") from None
            except BridgeError as error:
                await self._record_failure(evidence.key, error, started)
                if getattr(error, "context_limit", False) and window:
                    await self._note_window(evidence.key, window, fits=False)
                if (not remaining or not tiers
                        or (error.status in (400, 404, 413) and not getattr(error, "route_rejected", False))):
                    raise
                # The failure may have cooled routes that share its upstream: drop them.
                live = {item.key for tier in tiers for item in await self.registry.eligible(tier)}
                remaining = [item for item in remaining if item.key in live]
                if not remaining:
                    raise
                _log_failure(error)
                first = False
        raise BridgeError(503, "No FreeModels route answered.")

    def _note_route(self, scope: str, route: registry_module.RouteKey, *, answered: bool = False,
                    speed: float | None = None) -> None:
        """Remember and announce the route a session's request is trying now, or that just answered it."""
        if not scope:
            return
        info = {"source": SOURCE_LABELS.get(route.router, route.router), "router": route.router,
                "model": route.model_id, "at": time.time(), "answered": answered, "tokens_per_s": speed}
        if answered:
            # Re-inserted so the most recently active session is the last one evicted.
            history = self._answered.pop(scope, None) or deque(maxlen=MAX_ANSWERED)
            history.append(info)
            self._answered[scope] = history
        else:
            self._routes.pop(scope, None)
            self._routes[scope] = info
        for table in (self._routes, self._answered):
            while len(table) > MAX_ROUTE_SESSIONS:
                table.pop(next(iter(table)))
        for listener in list(self.route_listeners):
            try:
                listener(scope, info)
            except Exception:
                log.debug("FreeModels route listener failed", exc_info=True)

    async def route_of(self, request: Request) -> Response:
        """The source and model last used by one Claude Code session (`?session=`), for the CLI band."""
        session = request.query_params.get("session", "")
        if not SESSION_ID.fullmatch(session):
            return JSONResponse({"route": None, "answered": []}, headers={"cache-control": "no-store"})
        return JSONResponse({"route": self._routes.get(session), "answered": list(self._answered.get(session, ()))},
                            headers={"cache-control": "no-store"})

    def _attempt_limit(self, route: registry_module.RouteKey) -> float:
        """Seconds a route may take to start while others wait: three times its usual first-token time."""
        if route.router == "opencode":
            return TEXT_ONLY_ATTEMPT_TIMEOUT
        hint = self.registry.first_token_hint(route)
        if hint is None:
            return ATTEMPT_TIMEOUT
        return min(ATTEMPT_TIMEOUT, max(MIN_ATTEMPT_TIMEOUT, 3 * hint / 1000))

    async def _open_chat(self, evidence: registry_module.RouteEvidence, payload: dict[str, Any],
                         timeout: float | None = None) -> httpx.Response:
        route = evidence.key
        label = route.router
        router = await asyncio.to_thread(_find_router, route.router)
        if router is None:
            raise BridgeError(503, f"The {label} connection is not saved.", final=True)
        if (registry_module.connection_fingerprint(router) != evidence.connection_fingerprint
                or evidence.free_verified_until <= time.time()):
            self.registry.invalidate_discovery()  # the cached catalog saw an older connection
            raise BridgeError(409, f"The {label} connection no longer has current free-route verification.", final=True)
        url = f"{_base_url(router.url)}/v1/chat/completions"
        headers = {"authorization": f"Bearer {router.key}", "accept": "text/event-stream",
                   "user-agent": "claude-bridge/0.1.0"}
        kwargs: dict[str, Any] = {"json": payload, "headers": headers}
        if timeout is not None:
            kwargs["timeout"] = httpx.Timeout(timeout)
        try:
            request = self._http.build_request("POST", url, **kwargs)
        except (ValueError, TypeError, RecursionError, httpx.InvalidURL):
            raise BridgeError(400, "The FreeModels request could not be encoded.", final=True) from None
        try:
            response = await self._http.send(request, stream=True)
        except httpx.HTTPError as error:
            raise BridgeError(502, f"The {label} connection did not answer ({type(error).__name__}).") from None
        if response.status_code == 200:
            return response
        try:
            if response.is_redirect or 300 <= response.status_code < 400:
                raise BridgeError(502, f"The {label} connection redirects. Set the final URL.", final=True)
            data = _parse_json(await _read_limited(response))
            if _is_exhaustion(response.status_code, data):
                raise _rate_error(route.router, _cooldown_until(response.headers, data, time.time()))
            if response.status_code in (401, 403):
                raise BridgeError(response.status_code, f"The {label} connection refused the request.", final=True)
            if 400 <= response.status_code < 500:
                if "context_length_exceeded" in _error_code_strings(data):
                    too_long = BridgeError(400, "prompt is too long: The selected FreeModels route rejected the context.",
                                           final=True)
                    # Another route may have a bigger window; only when none has does Claude Code see this and compact.
                    too_long.route_rejected = True  # type: ignore[attr-defined]
                    too_long.context_limit = True  # type: ignore[attr-defined]
                    raise too_long
                status = response.status_code if response.status_code in (400, 404, 413) else 400
                rejected = BridgeError(status, f"The {label} route rejected the request (HTTP {response.status_code}).",
                                       final=True)
                rejected.route_rejected = True  # type: ignore[attr-defined]  # another route may accept it
                raise rejected
            raise BridgeError(502, f"The {label} connection failed (HTTP {response.status_code}).")
        finally:
            with anyio.CancelScope(shield=True):
                await response.aclose()

    # ----- UI: state and evidence -------------------------------------

    async def ui_choices(self, request: Request) -> Response:
        return JSONResponse(await self.choices(), headers={"cache-control": "no-store"})

    async def ui_state(self, request: Request) -> Response:
        rows = await self.registry.list_candidates(
            include_unavailable=request.query_params.get("unavailable") == "1")
        models = self._models_from_rows(rows, await self.pinned.get())
        named = {choice_of_public(model["id"]): {**model, "routes": [], "smart_routes": []}
                 for model in models if choice_of_public(model["id"]) not in TIERS}
        tier_routes = {tier: [] for tier in TIERS}
        def stats(route: dict) -> tuple:
            latency = route["first_token_ms"] if route["first_token_ms"] is not None else route["median_latency_ms"]
            return (route["recent_success_rate"], latency if latency is not None else math.inf,
                    route["last_used_at"], route["last_success_at"])

        def sort_routes(routes: list[dict], choice: str) -> None:
            # The same order the router uses: the choice's strategy, verified ahead of assumed, cooled last.
            routes.sort(key=lambda route: (route["router"], route["model_id"], route["upstream_id"] or ""))
            routes[:] = sorted(order_by_strategy(strategy_of(choice), routes, stats),
                               key=lambda route: (route["cooled"], route["assumed"]))
        for row in rows:
            if row["qualified"]:
                smart_route = {
                    "router": row["router"], "model_id": row["model_id"],
                    "upstream_id": row["upstream_id"], "pricing": row["pricing"],
                    "assumed": row["assumed"], "recent_success_rate": row["recent_success_rate"],
                    "median_latency_ms": row["median_latency_ms"], "first_token_ms": row["first_token_ms"],
                    "last_used_at": row["last_used_at"], "last_success_at": row["last_success_at"],
                    "cooled": row["cooled"], "cooldown_until": row["cooldown_until"],
                }
                if row["tier"] in tier_routes:
                    tier_routes[row["tier"]].append(smart_route)
                for choice in named:
                    if matches(choice, row["router"], row["model_id"], row["tier"],
                               allow_flat=row.get("imported", False), catalog_name=row.get("catalog_name")):
                        named[choice]["smart_routes"].append({**smart_route})
            model_id, router = row["model_id"], row["router"]
            choice = row_choice(model_id, row.get("catalog_name"))
            if choice is None or choice not in named:
                continue
            exact = matches(choice, router, model_id, row["tier"], allow_flat=row.get("imported", False),
                            catalog_name=row.get("catalog_name"))
            if exact and row["smart_eligible"]:
                status = "Ready"
            elif not row["available"]:
                status = "Route unavailable"
            elif not exact or (not row["exact"] and not row["imported"]):
                status = "Exact model not verified"
            elif row["cooled"]:
                status = "In cooldown"
            else:
                status = "Not qualified for Smart"
            named[choice]["routes"].append({
                "router": router, "model_id": model_id, "status": status,
            })
        tiers = self._tiers_from_rows(rows)
        for tier in tiers:
            choice = choice_of_public(tier["id"])
            routes = tier_routes[choice]
            sort_routes(routes, choice)
            tier["routes"] = routes
        for choice, model in named.items():
            sort_routes(model["smart_routes"], choice)
            model["strategy"] = [STRATEGY_TEXT[strategy_of(choice)]]
        counts = {router.name: [0, 0] for router in await asyncio.to_thread(registry_module._load_routers)}
        for row in rows:
            count = counts.setdefault(row["router"], [0, 0])
            count[0 if row["available"] else 1] += 1
        sources = [{"router": name, "available": count[0], "disabled": count[1]}
                   for name, count in sorted(counts.items())]
        return JSONResponse({"tiers": tiers, "models": models, "sources": sources,
                             "admin_login": await asyncio.to_thread(admin.has_login),
                             "named_models": [named[choice_of_public(model["id"])] for model in models
                                              if choice_of_public(model["id"]) in named],
                             "strategy": SMART_ROUTING_STRATEGY, "named_strategy": SMART_NAMED_STRATEGY,
                             "expired_assignments": sum(bool(row["assignment_expired"]) for row in rows),
                             "candidates": rows}, headers={"cache-control": "no-store"})

    async def ui_put_admin(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"email", "password"}, {"email", "password"})
        email, password = body["email"], body["password"]
        if not all(isinstance(value, str) and value.strip() for value in (email, password)):
            raise BridgeError(400, "Enter the email and password of the FreeLLMAPI dashboard.")
        try:
            await asyncio.to_thread(admin.save_login, email.strip(), password)
        except OSError:
            raise BridgeError(500, "The login could not be saved.") from None
        return JSONResponse({"admin_login": True}, headers={"cache-control": "no-store"})

    async def ui_enable_route(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"router", "model_id"}, {"router", "model_id"})
        if body["router"] != "freellmapi" or not _valid_token(body["model_id"]):
            raise BridgeError(400, "Only FreeLLMAPI routes can be enabled here.")
        routers = await asyncio.to_thread(registry_module._load_routers)
        router = next((item for item in routers if item.name == "freellmapi"), None)
        if router is None:
            raise BridgeError(409, "FreeLLMAPI is not set up.")
        result = await admin.enable_model(registry_module._base_url(router.url), body["model_id"],
                                          transport=self.registry._transport)
        self.registry.invalidate_discovery()
        return JSONResponse({"result": result}, headers={"cache-control": "no-store"})

    async def ui_put_pinned(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"id", "pinned"}, {"id", "pinned"})
        choice = choice_of_public(body["id"])
        if choice is None or choice in TIERS or not isinstance(body["pinned"], bool):
            raise BridgeError(400, "Choose a named FreeModels model and true or false.")
        await self.pinned.set(choice, body["pinned"])
        return JSONResponse(await self.choices(), headers={"cache-control": "no-store"})

    async def ui_put_evidence(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"router", "model_id", "upstream_id", "tier", "free_verified_until"},
                          {"router", "model_id", "upstream_id", "tier", "free_verified_until"})
        router = body["router"]
        model_id = body["model_id"]
        upstream_id = body["upstream_id"]
        tier = body["tier"]
        until = body["free_verified_until"]
        if not isinstance(router, str) or router not in router_settings.SOURCES:
            raise BridgeError(400, "Unknown router.")
        if not _valid_token(model_id) or not _valid_token(upstream_id):
            raise BridgeError(400, "Invalid route identity.")
        if not isinstance(tier, str) or tier not in TIERS:
            raise BridgeError(400, "Unknown FreeModels tier.")
        if type(until) not in (int, float) or (isinstance(until, float) and not math.isfinite(until)):
            raise BridgeError(400, "free_verified_until must be a Unix timestamp.")
        now = time.time()
        if until <= now:
            raise BridgeError(400, "free_verified_until must be in the future.")
        if until > now + 7 * 24 * 3600:
            raise BridgeError(400, "free_verified_until must be within seven days.")
        discovery = await self.registry._discover()
        route = discovery.routes.get((router, model_id))
        if route is None:
            raise BridgeError(400, "The route was not found in discovery or its metadata is ambiguous.")
        if route.upstream_id is None:
            raise BridgeError(400, "The route's upstream connection is ambiguous.")
        if route.upstream_id != upstream_id:
            raise BridgeError(400, "The upstream connection contradicts the discovered route.")
        if not route.available:
            raise BridgeError(400, "The route is unavailable.")
        if route.free_state == "no":
            raise BridgeError(400, "The catalog marks the route as paid.")
        if route.tier is not None and route.tier != tier:
            raise BridgeError(400, "The tier contradicts the discovered route metadata.")
        fingerprint = discovery.fingerprints.get(router)
        if not fingerprint:
            raise BridgeError(400, f"No saved {router} connection was found.")
        await self.registry.put_evidence(registry_module.RouteEvidence(
            key=registry_module.RouteKey(router, model_id, upstream_id), tier=tier,
            connection_fingerprint=fingerprint, free_verified_until=until))
        self.registry.invalidate_discovery()
        rows = await self.registry.list_candidates()
        for row in rows:
            if (row["router"] == router and row["model_id"] == model_id
                    and row["upstream_id"] == upstream_id):
                return JSONResponse(row)
        raise BridgeError(409, "The route changed before the evidence could be saved.")

    # ----- UI: previews -----------------------------------------------

    def _store_preview(self, payload: dict) -> str:
        now = time.time()
        self._previews = {key: value for key, value in self._previews.items() if value["expires"] > now}
        while len(self._previews) >= MAX_PREVIEWS:
            self._previews.pop(next(iter(self._previews)))
        preview_id = secrets.token_urlsafe(16)
        payload["expires"] = now + PREVIEW_TTL
        self._previews[preview_id] = payload
        return preview_id

    def _take_preview(self, preview_id: object, kind: str) -> dict:
        if not isinstance(preview_id, str) or not preview_id:
            raise BridgeError(400, "preview_id is required.")
        now = time.time()
        self._previews = {key: value for key, value in self._previews.items() if value["expires"] > now}
        preview = self._previews.get(preview_id)
        if preview is None:
            raise BridgeError(400, "The preview is expired or unknown.")
        if preview["kind"] != kind:
            raise BridgeError(400, f"The preview is not a {kind} preview.")
        return self._previews.pop(preview_id)

    # ----- UI: import -------------------------------------------------

    async def ui_import_preview(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"router", "csv", "allow_assumed_smart"}, {"router", "csv"})
        router, csv_text = body["router"], body["csv"]
        allow_assumed_smart = body.get("allow_assumed_smart", False)
        if type(allow_assumed_smart) is not bool:
            raise BridgeError(400, "allow_assumed_smart must be true or false.")
        if not isinstance(router, str) or router not in router_settings.SOURCES:
            raise BridgeError(400, "Unknown router.")
        try:
            size = len(csv_text.encode("utf-8")) if isinstance(csv_text, str) else MAX_BODY
        except UnicodeEncodeError:
            size = MAX_BODY
        if not isinstance(csv_text, str) or size > registry_module.MAX_IMPORT_BYTES:
            raise BridgeError(400, "The import must be CSV text of at most 2 MiB.")
        try:
            counts = await self.registry.preview_import(router, csv_text)
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
        preview_id = self._store_preview({"kind": "import", "router": router, "csv": csv_text,
                                          "allow_assumed_smart": allow_assumed_smart})
        return JSONResponse({"preview_id": preview_id, "matching": counts["matching"],
                             "unmatched": counts["unmatched"], "invalid": counts["invalid"],
                             "catalog": counts["catalog"]})

    async def ui_import(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"preview_id"}, {"preview_id"})
        preview = self._take_preview(body["preview_id"], "import")
        try:
            counts = await self.registry.apply_import(
                preview["router"], preview["csv"], allow_assumed_smart=preview["allow_assumed_smart"])
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
        self.registry.invalidate_discovery()
        return JSONResponse({key: counts[key] for key in ("matching", "unmatched", "invalid")})

    # ----- UI: benchmark ----------------------------------------------

    async def _validate_benchmark_routes(self, routes: list[dict] | None, *, include_assumed: bool,
                                         automatic_catalog: bool = False, include_ready: bool = False,
                                         include_unavailable: bool = False, only_routers: set[str] | None = None) -> tuple[
            list[dict], list[dict], dict[registry_module.RouteKey, registry_module.RouteEvidence], list[dict]]:
        rows, probe_map = await self.registry.benchmark_candidates(
            include_assumed=include_assumed, include_unavailable=include_unavailable)
        if routes is None:
            routes = sorted((row for row in rows if (include_ready or not row["smart_eligible"])
                             and (only_routers is None or row["router"] in only_routers)),
                            key=lambda row: (not row["free_verified"], row["last_probe"]))
        by_model = {(row["router"], row["model_id"]): row for row in rows}
        eligible: list[dict] = []
        excluded: list[dict] = []
        selected: dict[registry_module.RouteKey, registry_module.RouteEvidence] = {}
        for item in routes:
            router, model_id, upstream_id = item["router"], item["model_id"], item["upstream_id"]
            identity = {"router": router, "model_id": model_id, "upstream_id": upstream_id}
            row = by_model.get((router, model_id))
            reason: str | None = None
            if router not in router_settings.SOURCES:
                reason = "Unknown router."
            elif row and row["upstream_id"] == upstream_id and row["direct"] and not row["available"]:
                reason = "Blocked by router settings. Enable the route in its service to test it."
            elif not _valid_token(model_id) or not _valid_token(upstream_id):
                reason = "Invalid route identity."
            elif _COMBO.match(model_id):
                reason = "Combos and aliases cannot be routes."
            else:
                key = registry_module.RouteKey(router, model_id, upstream_id)
                if row is None:
                    reason = "Route not found in discovery."
                elif row["upstream_id"] != upstream_id or (automatic_catalog and (
                        not row["direct"] or (router not in ("freellmapi", "opencode") and not row["exact"]))):
                    reason = "Exact upstream route not established."
                elif not row["available"]:
                    reason = "Route is unavailable."
                elif row["pricing"] == "paid":
                    reason = "Route is paid."
                elif row["cooled"]:
                    reason = "Route is in cooldown."
                elif key in probe_map:
                    approval = probe_map[key]
                    eligible.append({**identity, "pricing": "assumed" if approval.assumed else "verified",
                                     "benchmark_only": approval.benchmark_only,
                                     "pricing_source": row["pricing_source"],
                                     "pricing_checked_at": row["pricing_checked_at"]})
                    selected[key] = approval
                    continue
                elif row["pricing_lookup_pending"]:
                    reason = "Official pricing lookup unavailable; preview again later."
                else:
                    reason = "Pricing unverified."
            excluded.append({**identity, "reason": reason})
        return eligible, excluded, selected, rows

    @staticmethod
    def _routing_plan(rows: list[dict], eligible: list[dict], excluded: list[dict], *,
                      limit: int, automatic: bool, allow_assumed_smart: bool) -> tuple[list[dict], list[dict]]:
        def identity(row: dict) -> tuple:
            return row["router"], row["model_id"], row["upstream_id"]

        choices = {identity(row): {choice for choice in LABELS if matches(
            choice, row["router"], row["model_id"], row["benchmark_tier"],
            allow_flat=row.get("imported", False), catalog_name=row.get("catalog_name"))} for row in rows}
        ready = {choice for row in rows if row["smart_eligible"] for choice in choices[identity(row)]}

        def can_prepare(row: dict) -> bool:
            return not row["benchmark_only"] and (row["pricing"] != "assumed" or allow_assumed_smart)

        remaining = eligible.copy()
        scheduled = []
        if automatic:
            uncovered = set(LABELS) - ready
            while uncovered and remaining and len(scheduled) < limit:
                def gain(row: dict) -> int:
                    return len(choices.get(identity(row), set()) & uncovered) if can_prepare(row) else 0

                index = max(range(len(remaining)), key=lambda i: gain(remaining[i]))
                if not gain(remaining[index]):
                    break
                route = remaining.pop(index)
                scheduled.append(route)
                uncovered -= choices[identity(route)]
        split = limit - len(scheduled)
        scheduled.extend(remaining[:split])
        deferred = remaining[split:]
        # Display catalog spellings separately from strict matches used for routing and priorities.
        unverified_names = {}
        for row in rows:
            name = catalog_name_choice(row["model_id"])
            key = identity(row)
            if name in LABELS and name not in choices[key]:
                unverified_names[key] = name
        unverified_scheduled = {unverified_names.get(identity(row)) for row in scheduled}
        unverified_deferred = {unverified_names.get(identity(row)) for row in deferred}
        unverified_listed = set(unverified_names.values())
        coverage = []
        for choice, label in LABELS.items():
            def covers(row: dict) -> bool:
                return choice in choices.get(identity(row), set())

            planned_count = sum(covers(row) and can_prepare(row) for row in scheduled)
            deferred_count = sum(covers(row) and can_prepare(row) for row in deferred)
            reasons = sorted({row["reason"] for row in excluded if covers(row)})
            if choice in ready:
                status = "Ready"
            elif planned_count:
                status = "Test scheduled"
            elif deferred_count:
                status = "Deferred by request budget"
            elif choice in unverified_scheduled:
                status = "Benchmark scheduled; exact model not verified"
            elif choice in unverified_deferred:
                status = "Benchmark deferred by request budget; exact model not verified"
            elif any(covers(row) for row in eligible):
                status = "Test only; Smart not enabled"
            elif reasons:
                status = "No eligible route"
            elif not automatic and any(choice in group for group in choices.values()):
                status = "Not selected"
            elif choice in unverified_listed:
                status = "Found in catalog; exact model not verified"
            elif choice not in TIERS:
                status = "Not listed in available catalogs"
            else:
                status = "No matching route in available catalogs"
            coverage.append({"id": f"freemodels-{choice}", "label": label, "status": status,
                             "scheduled": planned_count, "deferred": deferred_count, "reasons": reasons})
        return scheduled, coverage

    async def ui_benchmark_preview(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"routes", "routers", "max_requests", "timeout_seconds", "include_assumed",
                                     "allow_assumed_smart", "parallel"}, {"timeout_seconds"})
        parallel = body.get("parallel", BENCHMARK_PARALLEL)
        if type(parallel) is not int or not 1 <= parallel <= MAX_PARALLEL:
            raise BridgeError(400, f"parallel must be an integer from 1 to {MAX_PARALLEL}.")
        include_assumed = body.get("include_assumed", False)
        allow_assumed_smart = body.get("allow_assumed_smart", False)
        if (type(include_assumed) is not bool or type(allow_assumed_smart) is not bool
                or (allow_assumed_smart and not include_assumed)):
            raise BridgeError(400, "Smart opt-in requires benchmark opt-in for assumed-free routes.")
        routes = body.get("routes", [])
        max_requests = body.get("max_requests")
        full_sweep = max_requests is None
        timeout_seconds = body["timeout_seconds"]
        if not isinstance(routes, list) or len(routes) > MAX_BENCH_ROUTES:
            raise BridgeError(400, f"routes must be a list of at most {MAX_BENCH_ROUTES} routes.")
        parsed_routes: list[dict] = []
        for item in routes:
            if (not isinstance(item, dict)
                    or set(item) != {"router", "model_id", "upstream_id"}
                    or not all(isinstance(item[field], str) for field in ("router", "model_id", "upstream_id"))):
                raise BridgeError(400, "Each route needs router, model_id and upstream_id strings.")
            if item not in parsed_routes:
                parsed_routes.append(item)
        if not full_sweep and (type(max_requests) is not int or not 2 <= max_requests <= MAX_MAX_REQUESTS):
            raise BridgeError(400, f"max_requests must be null or an integer from 2 to {MAX_MAX_REQUESTS}.")
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_TIMEOUT:
            raise BridgeError(400, f"timeout_seconds must be an integer from 1 to {MAX_TIMEOUT}.")
        only_routers = body.get("routers")
        if only_routers is not None:  # the providers to sweep when no routes are picked by hand
            if (not isinstance(only_routers, list) or not only_routers
                    or not all(isinstance(name, str) and name in router_settings.SOURCES for name in only_routers)):
                raise BridgeError(400, "routers must be a non-empty list of known sources.")
            only_routers = set(only_routers)
        automatic = not parsed_routes
        eligible, excluded, selected, rows = await self._validate_benchmark_routes(
            parsed_routes or None, include_assumed=include_assumed, automatic_catalog=automatic,
            include_ready=full_sweep, include_unavailable=True, only_routers=only_routers)
        eligible_count = len(eligible)
        limit = eligible_count if full_sweep else max_requests // 2
        eligible, coverage = self._routing_plan(rows, eligible, excluded, limit=limit,
                                                automatic=automatic, allow_assumed_smart=allow_assumed_smart)
        request_ceiling = len(eligible) * (4 if full_sweep else 2)
        deferred = eligible_count - len(eligible)
        identities = [{key: row[key] for key in ("router", "model_id", "upstream_id")} for row in eligible]
        keys = [registry_module.RouteKey(**row) for row in identities]
        selected = {key: selected[key] for key in keys}
        preview_id = self._store_preview({"kind": "benchmark", "routes": identities, "evidence": selected,
                                          "max_requests": request_ceiling, "timeout_seconds": timeout_seconds, "parallel": parallel,
                                          "automatic": automatic, "include_assumed": include_assumed,
                                          "full_sweep": full_sweep, "allow_assumed_smart": allow_assumed_smart})
        return JSONResponse({"preview_id": preview_id, "eligible": eligible, "excluded": excluded, "deferred": deferred,
                             "coverage": coverage, "full_sweep": full_sweep, "parallel": parallel,
                             "max_generation_requests": request_ceiling})

    async def ui_benchmark_start(self, request: Request) -> Response:
        _require_ui(request)
        body = await _body(request, {"preview_id"}, {"preview_id"})
        preview = self._take_preview(body["preview_id"], "benchmark")
        routes = preview["routes"]
        if not routes:
            raise BridgeError(400, "The benchmark preview has no eligible routes.")
        eligible, excluded, selected, _ = await self._validate_benchmark_routes(
            routes, include_assumed=preview["include_assumed"], automatic_catalog=preview["automatic"])
        if excluded or len(eligible) != len(routes) or any(
                selected[key].connection_fingerprint != original.connection_fingerprint
                or selected[key].tier != original.tier or selected[key].assumed != original.assumed
                or selected[key].benchmark_only != original.benchmark_only
                for key, original in preview["evidence"].items()):
            raise BridgeError(400, "The benchmark preview is no longer valid; preview again.")
        if any(run.state == "running" for run in self._runs.values()):
            raise BridgeError(409, "A FreeModels benchmark is already running.")
        run_id = "bench_" + secrets.token_hex(8)
        run = _BenchmarkRun(
            id=run_id, routes=list(selected.values()), allow_assumed_smart=preview["allow_assumed_smart"],
            max_requests=preview["max_requests"], timeout_seconds=preview["timeout_seconds"],
            parallel=preview["parallel"], full_sweep=preview["full_sweep"])
        self._runs[run_id] = run
        self._prune_runs()
        run.task = asyncio.create_task(self._run_benchmark(run))
        return JSONResponse({"id": run_id})

    def _prune_runs(self) -> None:
        if len(self._runs) <= 32:
            return
        for run_id in list(self._runs):
            if len(self._runs) <= 32:
                break
            task = self._runs[run_id].task
            if task is not None and task.done():
                del self._runs[run_id]

    async def ui_benchmark_get(self, request: Request) -> Response:
        run = self._runs.get(request.path_params["id"])
        if run is None:
            raise BridgeError(404, "Unknown benchmark.")
        return JSONResponse(run.snapshot(), headers={"cache-control": "no-store"})

    async def ui_benchmark_delete(self, request: Request) -> Response:
        _require_ui(request)
        run = self._runs.get(request.path_params["id"])
        if run is None:
            raise BridgeError(404, "Unknown benchmark.")
        run.request_cancel()
        return JSONResponse(run.snapshot(), headers={"cache-control": "no-store"})

    # ----- benchmark execution ----------------------------------------

    async def _run_benchmark(self, run: _BenchmarkRun) -> None:
        active: dict[asyncio.Task, tuple[registry_module.RouteEvidence, int, tuple[str, str]]] = {}
        try:
            pending = deque((evidence, 0) for evidence in run.routes)
            cooling: list[tuple[registry_module.RouteEvidence, int, float]] = []
            busy: set[tuple[str, str]] = set()
            while not run.cancelled:
                while len(active) < run.parallel and pending and not run.cancelled:
                    # Reserve two requests for every active worker so a capped run never overshoots.
                    if run.max_requests - run.attempted - 2 * len(active) < 2:
                        break
                    index = next((i for i, (evidence, _) in enumerate(pending)
                                  if (evidence.key.router, evidence.key.upstream_id) not in busy), None)
                    if index is None:
                        break
                    evidence, executions = pending[index]
                    eligible, retry_at = await self._probe_status(evidence)
                    if run.cancelled:
                        break
                    if not eligible:
                        del pending[index]
                        if retry_at > time.time():
                            cooling.append((evidence, executions, retry_at))
                        continue
                    del pending[index]
                    connection = (evidence.key.router, evidence.key.upstream_id)
                    busy.add(connection)
                    task = asyncio.create_task(self._probe_route(run, evidence, run.timeout_seconds))
                    active[task] = (evidence, executions, connection)
                if active:
                    finished, _ = await asyncio.wait(tuple(active), return_when=asyncio.FIRST_COMPLETED)
                    for task in finished:
                        evidence, executions, connection = active.pop(task)
                        busy.discard(connection)
                        try:
                            result = task.result()
                        except asyncio.CancelledError:
                            if run.cancelled:
                                raise
                            result = None
                        except Exception:
                            result = None
                        if result is None:
                            continue
                        result = dict(result)
                        requeue = (not run.cancelled and executions < BENCHMARK_ROUTE_RETRIES
                                   and (result["rate_limited"] or result["timed_out"]))
                        if requeue:
                            result["requeued"] = True
                        run.results.append(result)
                        if result["passed"] and evidence.assumed and run.allow_assumed_smart and not evidence.benchmark_only:
                            await self.registry.put_evidence(dataclasses.replace(evidence, free_verified_until=registry_module.NO_EXPIRY))
                            self.registry.invalidate_discovery()
                        if requeue:
                            pending.append((evidence, executions + 1))
                    continue
                if pending:
                    break  # request budget cannot start another route
                now = time.time()
                ready = [item for item in cooling if item[2] <= now]
                if ready:
                    cooling = [item for item in cooling if item[2] > now]
                    pending.extend((evidence, executions) for evidence, executions, _ in ready)
                    continue
                if cooling:
                    reset = min(item[2] for item in cooling)
                    run.resume_at = reset
                    await asyncio.sleep(max(0, reset - time.time()))
                    run.resume_at = None
                    continue
                break
            if not run.cancelled and run.state == "running":
                run.state = "completed"
        except asyncio.CancelledError:
            run.state = "cancelled"
            raise
        except Exception:
            if run.state == "running":
                run.state = "failed"
        finally:
            for task in list(active):
                task.cancel()
            if active:
                await asyncio.gather(*active, return_exceptions=True)
            run.resume_at = None

    async def _probe_status(self, evidence: registry_module.RouteEvidence) -> tuple[bool, float]:
        try:
            # cached: a fresh catalog fetch of every router (~3 s) before each of the run's thousands of probes made it crawl
            rows, approvals = await self.registry.benchmark_candidates(include_assumed=evidence.assumed, cached=True)
        except Exception:
            return False, 0.0
        item = approvals.get(evidence.key)
        if (item and item.tier == evidence.tier and item.assumed == evidence.assumed
                and item.benchmark_only == evidence.benchmark_only
                and item.connection_fingerprint == evidence.connection_fingerprint):
            return True, 0.0
        for row in rows:
            if (row["router"] == evidence.key.router and row["model_id"] == evidence.key.model_id
                    and row["upstream_id"] == evidence.key.upstream_id and row["cooled"]):
                return False, float(row.get("cooldown_until") or 0.0)
        return False, 0.0

    async def _still_probe_eligible(self, evidence: registry_module.RouteEvidence) -> bool:
        eligible, _ = await self._probe_status(evidence)
        return eligible

    async def _probe_route(self, run: _BenchmarkRun, evidence: registry_module.RouteEvidence,
                           timeout: int) -> dict | None:
        route = evidence.key
        started = time.monotonic()
        result: dict[str, Any] = {
            "router": route.router, "model_id": route.model_id, "upstream_id": route.upstream_id,
            "passed": False, "tool_call": False, "tool_result": False, "attempts": 0,
            "benchmark_only": evidence.benchmark_only,
            "first_ms": None, "total_ms": None, "rate_limited": False, "timed_out": False,
            "requeued": False, "cooldown_until": None, "error": None,
        }
        first_ms: float | None = None
        attempts = 0
        try:
            if run.cancelled or run.attempted >= run.max_requests:
                return None
            run.attempted += 1
            attempts += 1
            result["attempts"] = attempts
            public_id = "toolu_probe_" + secrets.token_hex(6)
            try:
                message, captured = await self._probe_turn(
                    evidence, self._probe_payload_one(route.model_id), timeout, public_id)
                first_ms = captured.get("first_ms")
            except TimeoutError:
                result["timed_out"] = True
                result["error"] = "The request timed out."
                await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
                return self._finish_probe(result, first_ms, started)
            except BridgeError as error:
                await self._probe_failure(route, result, error)
                await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
                return self._finish_probe(result, first_ms, started)
            result["first_ms"] = first_ms
            tool_blocks = [block for block in message["content"] if block["type"] == "tool_use"]
            if (len(tool_blocks) != 1 or tool_blocks[0]["name"] != PROBE_TOOL
                    or message["stop_reason"] != "tool_use" or not captured.get("upstream_id")):
                result["error"] = "The model did not return the requested streaming tool call."
                await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
                return self._finish_probe(result, first_ms, started)
            result["tool_call"] = True
            if not await self._still_probe_eligible(evidence):
                result["error"] = "The route is no longer eligible for the tool result."
                return self._finish_probe(result, first_ms, started)
            marker = "probe_" + secrets.token_hex(6)
            payload_two = protocol.to_chat(
                self._probe_body_two(public_id, tool_blocks[0]["input"], marker),
                model_id=route.model_id, upstream_tool_ids={public_id: captured["upstream_id"]})
            if run.cancelled or run.attempted >= run.max_requests:
                result["error"] = "The request cap was reached before the tool result."
                await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
                return self._finish_probe(result, first_ms, started)
            run.attempted += 1
            result["attempts"] = attempts + 1
            try:
                reply, _ = await self._probe_turn(evidence, payload_two, timeout, "toolu_probe_result")
                text = "".join(block["text"] for block in reply["content"] if block["type"] == "text")
                if reply["stop_reason"] != "end_turn" or text.strip() != marker:
                    raise BridgeError(502, "The model did not echo the synthetic tool result.")
                result["tool_result"] = True
            except TimeoutError:
                result["timed_out"] = True
                result["error"] = "The request timed out."
                await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
                return self._finish_probe(result, first_ms, started)
            except BridgeError as error:
                await self._probe_failure(route, result, error)
                await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
                return self._finish_probe(result, first_ms, started)
            result["passed"] = True
            await self._record_probe(evidence, True, first_ms, _elapsed_ms(started))
            return self._finish_probe(result, first_ms, started)
        except asyncio.CancelledError:
            raise
        except Exception:
            result["error"] = "The probe failed."
            await self._record_probe(evidence, False, first_ms, _elapsed_ms(started))
            return self._finish_probe(result, first_ms, started)

    def _finish_probe(self, result: dict, first_ms: float | None, started: float) -> dict:
        result["first_ms"] = first_ms
        result["total_ms"] = _elapsed_ms(started)
        return result

    async def _probe_failure(self, route: registry_module.RouteKey, result: dict, error: BridgeError) -> None:
        result["error"] = error.message
        if error.status == 429:
            result["rate_limited"] = True
            result["cooldown_until"] = getattr(error, "cooldown_until", None)
            await self._record_limit(route, error)

    async def _record_probe(self, evidence: registry_module.RouteEvidence, passed: bool,
                            first_ms: float | None, total_ms: float | None) -> None:
        try:
            await self.registry.record_probe(evidence.key, passed=passed, first_ms=first_ms, total_ms=total_ms,
                                             benchmark_only=evidence.benchmark_only)
        except Exception:
            pass
        finally:
            self.registry.invalidate_discovery()

    @staticmethod
    def _probe_body_one(_model_id: str) -> dict:
        return {
            "max_tokens": 512,
            "system": "You are running a synthetic tool test. Call the freemodels_probe tool once with a short "
                      "value. Do not write an answer.",
            "messages": [{"role": "user", "content": "Call the freemodels_probe tool now."}],
            "tools": [{
                "name": PROBE_TOOL,
                "description": "Harmless synthetic test tool used only to check streaming tool calls.",
                "input_schema": {"type": "object", "properties": {"value": {"type": "string"}},
                                 "required": ["value"], "additionalProperties": False},
            }],
            "tool_choice": {"type": "tool", "name": PROBE_TOOL, "disable_parallel_tool_use": True},
        }

    def _probe_payload_one(self, model_id: str) -> dict:
        return protocol.to_chat(self._probe_body_one(model_id), model_id=model_id, upstream_tool_ids={})

    @staticmethod
    def _probe_body_two(public_id: str, tool_input: dict, marker: str) -> dict:
        return {
            "max_tokens": 512,
            "system": "You are running a synthetic tool test. Reply with exactly the text of the tool result.",
            "messages": [
                {"role": "user", "content": "Call the freemodels_probe tool now."},
                {"role": "assistant", "content": [
                    {"type": "tool_use", "id": public_id, "name": PROBE_TOOL, "input": tool_input},
                ]},
                {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": public_id, "content": marker},
                ]},
            ],
        }

    async def _probe_turn(self, evidence: registry_module.RouteEvidence, payload: dict[str, Any],
                          timeout: int, public_id: str) -> tuple[dict, dict]:
        captured: dict[str, Any] = {}
        started = time.monotonic()

        def new_tool_id(upstream_id: str) -> str:
            captured["upstream_id"] = upstream_id
            return public_id

        translator = protocol.ChatStream("freemodels-probe", new_tool_id=new_tool_id)

        async def run() -> dict:
            response = await self._open_chat(evidence, payload, timeout=timeout)
            try:
                async with aclosing(_chat_events(response)) as events:
                    async for chunk in events:
                        if "first_ms" not in captured:
                            captured["first_ms"] = _elapsed_ms(started)
                        try:
                            translator.feed(chunk)
                        except BridgeError as error:
                            raise self._stream_error(evidence.key, error, chunk, response.headers) from None
                translator.finish()
                return translator.result()
            finally:
                with anyio.CancelScope(shield=True):
                    await response.aclose()

        message = await asyncio.wait_for(run(), timeout=timeout)
        return message, captured

    # ----- shutdown ---------------------------------------------------

    async def shutdown(self) -> None:
        tasks: list[asyncio.Task] = []
        for run in self._runs.values():
            if run.task is not None and not run.task.done():
                run.request_cancel()
                tasks.append(run.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._http.aclose()
