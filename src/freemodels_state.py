"""FreeModels route state: keys, evidence, fingerprints and local observations.

Holds the pure state types, the shared module-level constants, key and
fingerprint helpers, and the normalisation of the one-file JSON state under
``data_dir``. The state file holds route keys, hashed connection
fingerprints, timestamps, latency numbers and import counts/observations; it
never holds API keys, prompts, tool arguments or tool results.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass

from src.mcp_servers import router_settings

TIERS: tuple[str, ...] = ("light", "standard", "heavy", "extreme")
PUBLIC_MODEL_PREFIX = "freemodels-"

OBSERVATION_TTL = 7 * 24 * 3600  # recent local tool round trip / ranking window
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 10_000
_MAX_HISTORY = 100
_STATE_FILE = "freemodels_registry.json"
_CATALOG_TIMEOUT = 20.0
_DISCOVERY_TTL = 10.0
OPENROUTER_PRICING_URL = "https://openrouter.ai/api/v1/models"
PRICING_TTL = 24 * 3600

_IMPORT_STATUSES = {
    "ok", "not_found", "invalid", "auth", "no_credit", "bad_request",
    "rate_limit", "timeout", "server_error", "connection", "bad_response",
    "empty", "error", "paid",
}
_ALIAS_TARGET_FIELDS = (
    "alias_of", "aliasOf", "alias_target", "aliasTarget", "target", "targets",
    "canonical_id", "canonicalId", "maps_to", "mapsTo", "upstream_model", "upstreamModel",
)
_EXPLICIT_UPSTREAM_FIELDS = (
    "upstream_id", "upstreamId", "upstream", "connection_id", "connectionId",
    "connection", "provider_id", "providerId", "provider", "keyId", "key_id",
)
_POOL_FIELDS = (
    "quota_pool", "quotaPool", "pool_id", "poolId", "quota_group", "quotaGroup", "pool",
)
_COMBO_ID = re.compile(r"^(?:combo/|auto$|auto/|auto:|default$)", re.I)
_NON_CHAT_KINDS = {
    "embedding", "embeddings", "image", "video", "audio", "speech",
    "transcription", "rerank", "music", "moderation",
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def public_model_id(tier: str) -> str:
    """The public ClaudeBridge model ID for a FreeModels tier."""
    if tier not in TIERS:
        raise ValueError("Unknown FreeModels tier.")
    return PUBLIC_MODEL_PREFIX + tier


@dataclass(frozen=True)
class RouteKey:
    router: str
    model_id: str
    upstream_id: str


@dataclass(frozen=True)
class RouteEvidence:
    key: RouteKey
    tier: str | None
    connection_fingerprint: str
    free_verified_until: float
    assumed: bool = False
    benchmark_only: bool = False
    imported: bool = False


def connection_fingerprint(router: router_settings.Router) -> str:
    """A stable non-secret fingerprint of a saved router connection."""
    material = f"{router.name}\0{_base_url(router.url)}\0{router.key}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _base_url(url: str) -> str:
    base = str(url).rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def _load_routers() -> list[router_settings.Router]:
    try:
        routers = router_settings.load(names=router_settings.SOURCES)
    except Exception:
        return []
    return [r for r in routers
            if isinstance(getattr(r, "name", None), str) and isinstance(getattr(r, "url", None), str)
            and isinstance(getattr(r, "key", None), str) and _base_url(r.url)]


def _key_id(key: RouteKey) -> str:
    return json.dumps([key.router, key.model_id, key.upstream_id], ensure_ascii=False)


def _key_fields(key_id: str) -> tuple[str, str, str] | None:
    try:
        parts = json.loads(key_id)
    except (TypeError, ValueError):
        return None
    if (isinstance(parts, list) and len(parts) == 3
            and all(isinstance(part, str) and part for part in parts)):
        return parts[0], parts[1], parts[2]
    return None


def _valid_key_value(value: object) -> bool:
    return isinstance(value, str) and bool(value) and not _CONTROL.search(value) and len(value) <= 1024


def _validate_key(key: RouteKey) -> None:
    if not isinstance(key, RouteKey):
        raise ValueError("key must be a RouteKey.")
    if key.router not in router_settings.SOURCES:
        raise ValueError("Unknown router.")
    if not _valid_key_value(key.model_id) or not _valid_key_value(key.upstream_id):
        raise ValueError("Invalid route key.")
    if _COMBO_ID.match(key.model_id):
        raise ValueError("Combos and aliases cannot be routes.")


def _number(value: object, *, non_negative: bool = True) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        try:
            if isinstance(value, bool) or value is None:
                return None
            value = float(value)
        except (TypeError, ValueError):
            return None
    number = float(value)
    if not math.isfinite(number) or (non_negative and number < 0):
        return None
    return number


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return isinstance(value, str) and value.strip().lower() in {"1", "true", "yes"}


def _empty_state() -> dict:
    return {"version": 1, "evidence": {}, "local": {}, "imported": {}, "cooldowns": {}}


def _normalise_state(raw: object) -> dict:
    state = _empty_state()
    if not isinstance(raw, dict):
        return state
    evidence = raw.get("evidence")
    if isinstance(evidence, dict):
        for key_id, item in evidence.items():
            fields = _key_fields(key_id)
            if not fields or not isinstance(item, dict):
                continue
            until = _number(item.get("free_verified_until"), non_negative=False)
            tier = item.get("tier")
            fingerprint = item.get("connection_fingerprint")
            if (until is None or tier not in TIERS
                    or not isinstance(fingerprint, str) or not fingerprint):
                continue
            state["evidence"][key_id] = {
                "router": fields[0], "model_id": fields[1], "upstream_id": fields[2],
                "tier": tier, "connection_fingerprint": fingerprint,
                "free_verified_until": float(until), "assumed": item.get("assumed") is True,
                "imported": item.get("imported") is True,
            }
    local = raw.get("local")
    if isinstance(local, dict):
        for key_id, history in local.items():
            if not _key_fields(key_id) or not isinstance(history, list):
                continue
            kept = []
            for item in history[-_MAX_HISTORY:]:
                if not isinstance(item, dict) or item.get("kind") not in ("probe", "chat", "learning", "import"):
                    continue
                at = _number(item.get("at"), non_negative=False)
                if at is None or not isinstance(item.get("passed"), bool):
                    continue
                kept.append({
                    "kind": item["kind"], "passed": item["passed"],
                    "first_ms": _number(item.get("first_ms")),
                    "total_ms": _number(item.get("total_ms")), "at": float(at),
                })
            if kept:
                state["local"][key_id] = kept
    imported = raw.get("imported")
    if isinstance(imported, dict):
        for key_id, item in imported.items():
            fields = _key_fields(key_id)
            if not fields or not isinstance(item, dict):
                continue
            tested_at = _number(item.get("tested_at"), non_negative=False)
            imported_at = _number(item.get("imported_at"), non_negative=False)
            if tested_at is None or imported_at is None:
                continue
            tier = item.get("tier")
            state["imported"][key_id] = {
                "router": fields[0], "model_id": fields[1], "upstream_id": fields[2],
                "source": item.get("source") if isinstance(item.get("source"), str) else fields[0],
                "tier": tier if tier in TIERS else None,
                "status": item.get("status") if isinstance(item.get("status"), str) else "",
                "tools": item.get("tools") if item.get("tools") in ("yes", "no") else None,
                "free": item.get("free") if item.get("free") in ("yes", "likely", "no", "unknown") else None,
                "seconds": _number(item.get("seconds")),
                "tested_at": float(tested_at), "imported_at": float(imported_at),
            }
    cooldowns = raw.get("cooldowns")
    if isinstance(cooldowns, dict):
        for scope, until in cooldowns.items():
            if not isinstance(scope, str) or not scope:
                continue
            number = _number(until, non_negative=False)
            if number is not None:
                state["cooldowns"][scope] = float(number)
    return state


def _normalise_routes_payload(payload: object) -> list[dict] | None:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for name in ("data", "models"):
            if isinstance(payload.get(name), list):
                return [row for row in payload[name] if isinstance(row, dict)]
    return None
