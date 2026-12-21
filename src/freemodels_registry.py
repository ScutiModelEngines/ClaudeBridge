"""FreeModels route discovery, evidence, local observations and benchmark import.

Saved OmniRoute and FreeLLMAPI connections are read with the existing
router_settings loader. Discovery only performs catalog GET requests (never a
generation request) and treats an unavailable or malformed answer as no routes.

Operational state lives in one JSON file under ``data_dir``. It holds route
keys, hashed connection fingerprints, timestamps, latency numbers and import
counts/observations; it never holds API keys, prompts, tool arguments or tool
results.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import math
import os
import re
import statistics
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import httpx

from src.freemodels_choices import choice_of_public, matches, named_tier, order_by_strategy, strategy_of
from src.mcp_servers import router_settings

TIERS: tuple[str, ...] = ("light", "standard", "heavy", "extreme")
PUBLIC_MODEL_PREFIX = "freemodels-"

OBSERVATION_TTL = 7 * 24 * 3600  # recent local tool round trip / ranking window
SIBLING_COOLDOWN_CAP = 3600.0  # longest rest one route's limit gives the other routes of its upstream
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 10_000
_MAX_HISTORY = 100
_STATE_FILE = "freemodels_registry.json"
_CATALOG_TIMEOUT = 20.0
_DISCOVERY_TTL = 10.0
OPENROUTER_PRICING_URL = "https://openrouter.ai/api/v1/models"
PRICING_TTL = 24 * 3600
NO_EXPIRY = 4102444800.0  # 2100-01-01: the user's opt-in for assumed-free routes has no timer

_IMPORT_STATUSES = {
    "ok", "not_found", "invalid", "auth", "no_credit", "bad_request",
    "rate_limit", "timeout", "server_error", "connection", "bad_response",
    "empty", "error", "paid",
}
_ALIAS_TARGET_FIELDS = (
    "alias_of", "aliasOf", "alias_target", "aliasTarget", "target", "targets",
    "canonical_id", "canonicalId", "maps_to", "mapsTo", "upstream_model", "upstreamModel",
)
# OpenCodeService lists its four tier names beside the models; they are aliases, not routes.
OPENCODE_TIERS = frozenset({"light", "standard", "heavy", "extreme"})
# openllm.sh's free plan includes these two hosted models (docs, 2026-12). Every other OpenLLM model needs a price in its row.
OPENLLM_FREE_MODELS = frozenset({"openllm/deepseek/deepseek-v4.1-flash", "openllm/qwen/qwen3.7-plus"})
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


@dataclass(frozen=True)
class _CatalogRoute:
    router: str
    model_id: str
    upstream_id: str | None
    tier: str | None
    available: bool
    free_state: str | None
    quota_pool: str | None
    exact: bool = False
    direct: bool = True
    catalog_name: str | None = None

    @property
    def public_price_id(self) -> str | None:
        prefix = "openrouter/"
        if (self.exact and self.upstream_id == "openrouter" and self.model_id.startswith(prefix)
                and self.model_id.count("/") == 2):
            return self.model_id[len(prefix):]
        return None


@dataclass
class _Discovery:
    routers: dict[str, router_settings.Router]
    fingerprints: dict[str, str]
    routes: dict[tuple[str, str], _CatalogRoute]

    def route(self, router: str, model_id: str) -> _CatalogRoute | None:
        return self.routes.get((router, model_id))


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
    return {"version": 1, "evidence": {}, "local": {}, "imported": {}, "cooldowns": {}, "windows": {}}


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
    windows = raw.get("windows")
    if isinstance(windows, dict):
        for name, tokens in windows.items():
            number = _number(tokens)
            if isinstance(name, str) and name and number is not None and number > 0:
                state["windows"][name] = int(number)
    return state


def _normalise_routes_payload(payload: object) -> list[dict] | None:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for name in ("data", "models"):
            if isinstance(payload.get(name), list):
                return [row for row in payload[name] if isinstance(row, dict)]
    return None


def _allowed(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str) and value.strip().lower() in {"false", "0", "no", "disabled", "inactive", "unavailable"}:
        return False
    return True


def _row_available(row: dict) -> bool:
    for field in ("available", "enabled", "isActive", "active"):
        if field in row and not _allowed(row[field]):
            return False
    for field in ("disabled", "isDisabled", "is_disabled", "inactive"):
        if field in row and _truthy(row[field]):
            return False
    status = row.get("status")
    if isinstance(status, str) and status.strip().lower() in {"disabled", "inactive", "unavailable", "removed"}:
        return False
    return True


def _meta(row: dict) -> dict:
    for name in ("metadata", "meta"):
        if isinstance(row.get(name), dict):
            return row[name]
    return {}


def _row_kind(row: dict) -> str | None:
    for name in ("kind", "modality"):
        value = row.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return None


def _service_tier(row: dict) -> str | None:
    for source in (row, _meta(row)):
        for name in ("tier", "combo", "chat_combo", "chatCombo"):
            value = source.get(name)
            if isinstance(value, str) and value.strip().lower() in TIERS:
                return value.strip().lower()
        for name in ("score", "intelligence_score", "intelligenceScore"):
            value = source.get(name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                continue
            score = float(value)
            if score < 30:
                return None
            return "extreme" if score >= 90 else "heavy" if score >= 78 else "standard" if score >= 55 else "light"
    return None


def _price_amounts(node: object, priced: bool = False):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "conditions":
                continue
            priced_here = priced or bool(re.search("pric|cost", str(key), re.I))
            yield from _price_amounts(value, priced_here)
    elif isinstance(node, list):
        for value in node:
            yield from _price_amounts(value, priced)
    elif priced and not isinstance(node, bool):
        try:
            yield float(node)
        except (TypeError, ValueError):
            pass


def _catalog_free_state(row: dict) -> str | None:
    """Explicit catalog pricing only: "yes" (zero price), "no" (paid), None unknown."""
    values = list(_price_amounts(row))
    explicit = row.get("free")
    if isinstance(explicit, str):
        explicit = explicit.strip().lower()
    is_free = row.get("isFree")
    if (explicit is False or explicit in ("no", "paid", "false")
            or is_free is False or any(value > 0 for value in values)):
        return "no"
    if any(value != 0 for value in values):
        return None
    pricing = row.get("pricing")
    if (explicit is True or explicit in ("yes", "free", "true") or is_free is True
            or (isinstance(pricing, dict)
                and all(_number(pricing.get(key)) == 0 for key in ("prompt", "completion")))):
        return "yes"
    return None


def _single_string(values: list[str]) -> tuple[bool, str | None]:
    """(consistent, value) for a list of explicit identifiers."""
    distinct = sorted(set(values))
    if len(distinct) > 1:
        return False, None
    return True, distinct[0] if distinct else None


def _explicit_upstream(row: dict) -> tuple[bool, str | None]:
    values: list[str] = []
    for source in (row, _meta(row)):
        for name in _EXPLICIT_UPSTREAM_FIELDS:
            value = source.get(name)
            if isinstance(value, dict):
                value = value.get("id") or value.get("name")
            if isinstance(value, str) and value.strip():
                values.append(value.strip())
    consistent, value = _single_string(values)
    return consistent, value


def _derived_upstream(router: str, row: dict, model_id: str) -> str | None:
    meta = _meta(row)
    for source in (row, meta):
        owned = source.get("owned_by") or source.get("ownedBy")
        if isinstance(owned, str) and owned.strip():
            return owned.strip()
    if router in ("omniroute", "freeclaudecode", "ninerouter"):
        prefix = model_id.split("/", 1)[0] if "/" in model_id else ""
        if prefix and not _COMBO_ID.match(prefix):
            return prefix
        return None
    if router == "freellmapi":
        platform = row.get("platform") or meta.get("platform")
        key_label = row.get("keyLabel") or meta.get("keyLabel")
        if isinstance(platform, str) and platform.strip():
            if platform.strip() == "custom":
                if isinstance(key_label, str) and key_label.strip():
                    return key_label.strip()
                return None
            return platform.strip()
        if isinstance(key_label, str) and key_label.strip():
            return key_label.strip()
        if "/" in model_id and not model_id.startswith("custom:"):
            prefix = model_id.split("/", 1)[0]
            if prefix and not _COMBO_ID.match(prefix):
                return prefix
    return None


def _metadata_upstream(row: dict) -> tuple[bool, str | None]:
    consistent, explicit = _explicit_upstream(row)
    if not consistent:
        return False, None
    if explicit is not None:
        return True, explicit
    for source in (row, _meta(row)):
        owned = source.get("owned_by") or source.get("ownedBy")
        if isinstance(owned, str) and owned.strip():
            return True, owned.strip()
    return True, None


def _upstream_of(router: str, row: dict, model_id: str) -> tuple[bool, str | None]:
    if router == "openllm":
        return True, "openllm"  # its owned_by names the model's maker, not a separate quota
    consistent, explicit = _metadata_upstream(row)
    if not consistent:
        return False, None
    if explicit is not None:
        return True, explicit
    return True, _derived_upstream(router, row, model_id)


def _pool_of(row: dict) -> str | None:
    values: list[str] = []
    for source in (row, _meta(row)):
        for name in _POOL_FIELDS:
            value = source.get(name)
            if isinstance(value, str) and value.strip():
                values.append(value.strip())
        quota = source.get("quota")
        if isinstance(quota, dict) and isinstance(quota.get("pool_id"), str) and quota["pool_id"].strip():
            values.append(quota["pool_id"].strip())
    consistent, value = _single_string(values)
    return value if consistent else None


def _alias_targets(row: dict) -> tuple[bool, str | None]:
    """(is_alias, single pinned target). Multiple/conflicting targets are ambiguous."""
    values: list[object] = []
    for source in (row, _meta(row)):
        for name in _ALIAS_TARGET_FIELDS:
            if name in source and source[name] not in (None, "", []):
                values.append(source[name])
    flagged = any(_truthy(source.get(name)) for source in (row, _meta(row))
                  for name in ("is_alias", "isAlias", "alias", "aliased"))
    flagged = flagged or row.get("type") == "alias" or _meta(row).get("type") == "alias"
    if not values:
        return flagged, None
    targets: list[str] = []
    for value in values:
        if isinstance(value, str):
            targets.append(value.strip())
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str):
                    targets.append(item.strip())
                elif isinstance(item, dict) and isinstance(item.get("model"), str):
                    targets.append(item["model"].strip())
                else:
                    return True, None
        else:
            return True, None
    consistent, target = _single_string([t for t in targets if t])
    if not consistent or target is None:
        return True, None
    return True, target


def _reject_row_row(router: str, row: dict, combo_names: set[str]) -> bool:
    if any(_truthy(source.get(name)) for source in (row, _meta(row))
           for name in ("isCombo", "is_combo", "is_combo_alias")):
        return True
    if row.get("type") == "combo" or _meta(row).get("type") == "combo":
        return True
    kind = _row_kind(row)
    if kind and kind in _NON_CHAT_KINDS:
        return True
    return False


def _source_free_state(router: str, model_id: str, row: dict) -> str | None:
    if router == "opencode":
        return "yes"
    state = _catalog_free_state(row)
    if router == "openllm" and state is None and model_id in OPENLLM_FREE_MODELS:
        return "yes"
    return state


def _parse_catalog(router: str, payload: object, combo_names: set[str]) -> dict[str, _CatalogRoute]:
    rows = _normalise_routes_payload(payload)
    if rows is None:
        return {}
    direct: dict[str, _CatalogRoute] = {}
    aliases: dict[str, tuple[str, dict]] = {}
    rejected: set[str] = set()

    for row in rows:
        model_id = row.get("id")
        if model_id is None:
            model_id = row.get("model")
        if not _valid_key_value(model_id):
            continue
        if _COMBO_ID.match(model_id) or model_id in combo_names or (
                router == "opencode" and model_id in OPENCODE_TIERS):
            rejected.add(model_id)
            continue
        if _reject_row_row(router, row, combo_names):
            rejected.add(model_id)
            continue
        is_alias, target = _alias_targets(row)
        if is_alias:
            upstream_ok, upstream = _metadata_upstream(row)
        else:
            upstream_ok, upstream = _upstream_of(router, row, model_id)
        if not upstream_ok:
            rejected.add(model_id)
            continue
        available = _row_available(row)
        tier = _service_tier(row)
        # OpenCodeService serves free models only (its own rule), so its list carries no price.
        free_state = _source_free_state(router, model_id, row)
        pool = _pool_of(row)
        if is_alias:
            if target is None or target == model_id:
                rejected.add(model_id)
                continue
            alias = (target, {
                "upstream": upstream, "available": available, "tier": tier,
                "free_state": free_state, "pool": pool,
            })
            if model_id in aliases and aliases[model_id] != alias:
                rejected.add(model_id)
            aliases[model_id] = alias
            continue
        exact = upstream is not None and (model_id.startswith(upstream + "/")
                or _explicit_upstream(row)[1] is not None)
        catalog_name = None
        if router == "freellmapi" and isinstance(row.get("name"), str) and row["name"].strip():
            catalog_name = row["name"].strip()
        route = _CatalogRoute(router, model_id, upstream, tier, available, free_state, pool, exact,
                              catalog_name=catalog_name)
        existing = direct.get(model_id)
        if existing is not None:
            if existing != route:
                rejected.add(model_id)
            continue
        direct[model_id] = route

    rejected.update(direct.keys() & aliases.keys())
    for model_id in rejected:
        direct.pop(model_id, None)

    resolved_aliases: dict[str, _CatalogRoute] = {}
    pending = [(model_id, target, info) for model_id, (target, info) in aliases.items()]
    for _ in range(4):
        if not pending:
            break
        next_pending = []
        for alias_id, target, info in pending:
            if alias_id in rejected:
                continue
            target_route = direct.get(target) or resolved_aliases.get(target)
            if target_route is None:
                next_pending.append((alias_id, target, info))
                continue
            if target_route.upstream_id is None:
                rejected.add(alias_id)
                continue
            if info["upstream"] is not None and info["upstream"] != target_route.upstream_id:
                rejected.add(alias_id)
                continue
            if (info["tier"] is not None and target_route.tier is not None
                    and info["tier"] != target_route.tier):
                rejected.add(alias_id)
                continue
            # Pricing must come from the pinned route; alias metadata is not proof.
            if info["free_state"] == "no" or target_route.free_state == "no":
                alias_free = "no"
            elif target_route.free_state == "yes":
                alias_free = "yes"
            else:
                alias_free = None
            route = _CatalogRoute(
                router, alias_id, target_route.upstream_id,
                info["tier"] if info["tier"] is not None else target_route.tier,
                info["available"] and target_route.available, alias_free,
                target_route.quota_pool or info["pool"], direct=False,
            )
            existing = resolved_aliases.get(alias_id)
            if existing is not None and existing != route:
                rejected.add(alias_id)
                resolved_aliases.pop(alias_id, None)
                continue
            resolved_aliases[alias_id] = route
        pending = next_pending
    for alias_id, _, _ in pending:
        rejected.add(alias_id)

    result = dict(direct)
    for model_id, route in resolved_aliases.items():
        if model_id in rejected:
            continue
        if model_id in result:
            if result[model_id] != route:
                result.pop(model_id, None)
            continue
        result[model_id] = route
    for model_id in rejected:
        result.pop(model_id, None)
    return result


class Registry:
    """FreeModels route registry backed by one JSON file in ``data_dir``."""

    def __init__(self, data_dir: Path, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._dir = Path(data_dir)
        self._path = self._dir / _STATE_FILE
        self._lock = asyncio.Lock()
        self._transport = transport
        self._discovery_lock = asyncio.Lock()
        self._discovery_renewing: dict[bool, bool] = {}
        self._tasks: set[asyncio.Task] = set()
        self._discovery_cache: dict[bool, tuple[float, _Discovery]] = {}
        self._pricing_lock = asyncio.Lock()
        self._public_prices: dict[str, str] = {}
        self._pricing_checked_at = 0.0
        self._pricing_retry_at = 0.0
        # In memory: when each route was last picked, so concurrent requests spread before their results are saved.
        self._picked: dict[str, float] = {}
        self._first_token_ms: dict[RouteKey, float] = {}

    async def _refresh_pricing(self, discovery: _Discovery) -> None:
        if not any(r.available and r.free_state is None and r.public_price_id for r in discovery.routes.values()):
            return
        async with self._pricing_lock:
            now = time.time()
            if now < max(self._pricing_retry_at, self._pricing_checked_at + PRICING_TTL):
                return
            self._pricing_retry_at = now + 60
            try:
                async with httpx.AsyncClient(transport=self._transport, timeout=5, trust_env=False) as client:
                    response = await client.get(OPENROUTER_PRICING_URL)
                    response.raise_for_status()
                    rows = _normalise_routes_payload(response.json())
            except (httpx.HTTPError, OSError, ValueError):
                return
            if rows is None:
                return
            prices: dict[str, str] = {}
            for row in rows:
                model_id = row.get("id")
                pricing = row.get("pricing")
                if not isinstance(model_id, str) or not isinstance(pricing, dict):
                    continue
                status = _catalog_free_state({"pricing": pricing})
                if status == "no" or (status == "yes" and ":free" == model_id[-5:]):
                    # Only the explicit free variant has portable public pricing.
                    if prices.get(model_id) != "no":
                        prices[model_id] = status
            self._public_prices = prices
            self._pricing_checked_at = now

    async def connection_fingerprint(self, router: str) -> str | None:
        """The current saved connection fingerprint for one router, or None."""
        routers = await asyncio.to_thread(_load_routers)
        for entry in routers:
            if entry.name == router:
                return connection_fingerprint(entry)
        return None

    # ----- persistence -------------------------------------------------

    def _read_state_sync(self) -> dict:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _empty_state()
        return _normalise_state(raw)

    def _write_state_sync(self, state: dict) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self._dir, prefix=self._path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(_normalise_state(state), file, ensure_ascii=False, separators=(",", ":"))
            os.replace(name, self._path)
        except BaseException:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise

    async def _snapshot(self) -> dict:
        async with self._lock:
            return await asyncio.to_thread(self._read_state_sync)

    async def _mutate(self, change):
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
            result = change(state)
            await asyncio.to_thread(self._write_state_sync, state)
            return result

    # ----- catalog discovery ------------------------------------------

    def invalidate_discovery(self) -> None:
        # A discovery already in flight must not repopulate the new cache.
        self._discovery_cache = {}

    async def _discover(self, *, include_unavailable: bool = False, cached: bool = False) -> _Discovery:
        if not cached:
            return await self._discover_fresh(include_unavailable=include_unavailable)
        now = time.monotonic()
        hit = self._discovery_cache.get(include_unavailable)
        if hit is not None:
            if hit[0] <= now:  # stale: answer now, renew behind the caller so no request waits on the routers
                self._renew_discovery(include_unavailable)
            return hit[1]
        async with self._discovery_lock:
            hit = self._discovery_cache.get(include_unavailable)
            if hit is not None:
                return hit[1]
            return await self._store_discovery(include_unavailable)

    async def _store_discovery(self, include_unavailable: bool) -> _Discovery:
        cache = self._discovery_cache
        discovery = await self._discover_fresh(include_unavailable=include_unavailable)
        # Do not cache an empty answer: a briefly down router should be retried on the next call.
        if discovery.routes or not discovery.routers:
            cache[include_unavailable] = (time.monotonic() + _DISCOVERY_TTL, discovery)
        return discovery

    def _renew_discovery(self, include_unavailable: bool) -> None:
        if self._discovery_renewing.get(include_unavailable):
            return

        async def renew() -> None:
            try:
                await self._store_discovery(include_unavailable)
            except Exception:
                pass  # the stale answer stays until the next try
            finally:
                self._discovery_renewing[include_unavailable] = False

        self._discovery_renewing[include_unavailable] = True
        self._tasks.add(task := asyncio.create_task(renew()))
        task.add_done_callback(self._tasks.discard)

    async def _discover_fresh(self, *, include_unavailable: bool = False) -> _Discovery:
        routers = await asyncio.to_thread(_load_routers)
        router_map = {router.name: router for router in routers}
        fingerprints = {name: connection_fingerprint(router) for name, router in router_map.items()}
        routes: dict[tuple[str, str], _CatalogRoute] = {}
        if not routers:
            return _Discovery(router_map, fingerprints, routes)
        async with httpx.AsyncClient(transport=self._transport, timeout=_CATALOG_TIMEOUT,
                                     follow_redirects=False, trust_env=False) as client:
            async def load(router: router_settings.Router) -> dict[str, _CatalogRoute] | None:
                combo_names: set[str] = set()
                base = _base_url(router.url)
                if router.name == "omniroute":
                    combo_names, payload = await asyncio.gather(
                        self._omni_combos(client, router),
                        self._get_json(client, f"{base}/v1/models", router.key, params={"kind": "chat"}),
                    )
                elif router.name == "freellmapi":
                    payload = await self._get_json(
                        client, f"{base}/v1/models", router.key, params={"available": "true"})
                elif router.name in ("opencode", "freeclaudecode", "openllm", "ninerouter"):
                    payload = await self._get_json(client, f"{base}/v1/models", router.key)
                else:
                    return None
                if combo_names is None or payload is None:
                    return None
                parsed = _parse_catalog(router.name, payload, combo_names)
                if include_unavailable and _normalise_routes_payload(payload) is not None:
                    broader = await self._unavailable_catalog(client, router)
                    for model_id, route in _parse_catalog(router.name, broader, combo_names).items():
                        if route.direct:
                            # Supplemental IDs are for display only; never promote them to callable routes.
                            parsed.setdefault(model_id, replace(route, available=False))
                return parsed

            loaded = await asyncio.gather(*(load(router) for router in routers))
        for router, parsed in zip(routers, loaded):
            if not parsed:
                continue
            for model_id, route in parsed.items():
                routes[(router.name, model_id)] = route
        return _Discovery(router_map, fingerprints, routes)

    async def _unavailable_catalog(self, client: httpx.AsyncClient, router: router_settings.Router) -> object:
        base = _base_url(router.url)
        if router.name == "freellmapi":
            return await self._get_json(client, f"{base}/v1/models", router.key, params={"available": "false"})
        payload = await self._get_json(client, f"{base}/api/models/catalog", router.key, params={"includeHidden": "1"})
        buckets = payload.get("catalog") if isinstance(payload, dict) else None
        if not isinstance(buckets, dict):
            return None
        return {"data": [{**model, "owned_by": provider} for provider, bucket in buckets.items()
                         if isinstance(bucket, dict) and isinstance(bucket.get("models"), list)
                         for model in bucket["models"] if isinstance(model, dict) and model.get("type") == "chat"]}

    async def _get_json(self, client: httpx.AsyncClient, url: str, key: str,
                        *, params: dict | None = None) -> object | None:
        try:
            response = await client.get(url, params=params, headers={"Authorization": f"Bearer {key}"})
        except (httpx.HTTPError, OSError, ValueError):
            return None
        if response.status_code != 200:
            return None
        try:
            return response.json()
        except (ValueError, TypeError):
            return None

    async def _omni_combos(self, client: httpx.AsyncClient, router: router_settings.Router) -> set[str] | None:
        names: set[str] = set()
        base = _base_url(router.url)
        offset = 0
        for _ in range(20):
            payload = await self._get_json(
                client, f"{base}/api/combos", router.key, params={"limit": 200, "offset": offset})
            if isinstance(payload, dict):
                combos = payload.get("combos")
                total = payload.get("total")
            elif isinstance(payload, list):
                combos, total = payload, None
            else:
                return None
            if not isinstance(combos, list):
                return None
            for combo in combos:
                if not isinstance(combo, dict):
                    return None
                ids = [combo.get(field) for field in ("name", "id")]
                callable_ids = {value for value in ids if _valid_key_value(value)}
                if not callable_ids:
                    return None
                names.update(callable_ids)
            offset += len(combos)
            if total is None and len(combos) < 200:
                return names
            if total is not None:
                if type(total) is not int or total < offset:
                    return None
                if offset == total:
                    return names
                if not combos:
                    return None
        return None

    # ----- evidence and observations ----------------------------------

    async def put_evidence(self, evidence: RouteEvidence) -> None:
        if not isinstance(evidence, RouteEvidence):
            raise ValueError("evidence must be a RouteEvidence.")
        _validate_key(evidence.key)
        if evidence.benchmark_only or evidence.tier not in TIERS:
            raise ValueError("Unknown FreeModels tier.")
        if (not isinstance(evidence.connection_fingerprint, str)
                or not evidence.connection_fingerprint.strip()):
            raise ValueError("A connection fingerprint is required.")
        until = _number(evidence.free_verified_until, non_negative=False)
        if until is None or until <= 0:
            raise ValueError("free_verified_until must be a Unix timestamp.")
        key_id = _key_id(evidence.key)

        def change(state: dict) -> None:
            state["evidence"][key_id] = {
                "router": evidence.key.router, "model_id": evidence.key.model_id,
                "upstream_id": evidence.key.upstream_id, "tier": evidence.tier,
                "connection_fingerprint": evidence.connection_fingerprint,
                "free_verified_until": float(until), "assumed": evidence.assumed,
                "imported": evidence.imported,
            }

        await self._mutate(change)

    async def record_probe(self, key: RouteKey, *, passed: bool, first_ms: float | None,
                           total_ms: float | None, benchmark_only: bool = False) -> None:
        await self._record(key, "learning" if benchmark_only else "probe", passed, first_ms, total_ms)

    async def record_chat(self, key: RouteKey, *, passed: bool, first_ms: float | None,
                          total_ms: float | None) -> None:
        await self._record(key, "chat", passed, first_ms, total_ms)

    async def _record(self, key: RouteKey, kind: str, passed: bool,
                      first_ms: float | None, total_ms: float | None) -> None:
        _validate_key(key)
        if not isinstance(passed, bool):
            raise ValueError("passed must be true or false.")
        first = None if first_ms is None else _number(first_ms)
        total = None if total_ms is None else _number(total_ms)
        if (first_ms is not None and first is None) or (total_ms is not None and total is None):
            raise ValueError("Latency values must be non-negative finite numbers.")
        key_id = _key_id(key)
        now = time.time()

        def change(state: dict) -> None:
            history = state["local"].setdefault(key_id, [])
            history.append({
                "kind": kind, "passed": passed, "first_ms": first,
                "total_ms": total, "at": float(now),
            })
            if len(history) > _MAX_HISTORY:
                del history[:-_MAX_HISTORY]

        await self._mutate(change)

    async def cooldown(self, key: RouteKey, *, until: float) -> None:
        _validate_key(key)
        until_value = _number(until, non_negative=False)
        if until_value is None:
            raise ValueError("until must be a Unix timestamp.")
        discovery = await self._discover(cached=True)
        route = discovery.route(key.router, key.model_id)
        scope = f"router:{key.router}"
        if (route is not None and route.upstream_id == key.upstream_id
                and route.available and route.quota_pool):
            scope = f"pool:{key.router}:{route.quota_pool}"
        elif key.router in ("freellmapi", "opencode", "omniroute", "freeclaudecode", "ninerouter"):
            scope = f"route:{key.router}:{key.upstream_id.casefold()}:{key.model_id.casefold()}"
        # One model's limit (often a 24 h reset hint) may be its own: its upstream's other routes rest at most an hour.
        windows = {scope: float(until_value),
                   f"upstream:{key.router}:{key.upstream_id.casefold()}": min(
                       float(until_value), time.time() + SIBLING_COOLDOWN_CAP)}

        def change(state: dict) -> None:
            cooldowns = state["cooldowns"]
            for name, value in windows.items():
                cooldowns[name] = max(value, cooldowns.get(name, 0.0))

        await self._mutate(change)

    # ----- learned context windows ------------------------------------

    @staticmethod
    def _window_name(key: RouteKey) -> str:
        return f"{key.router}|{key.model_id.casefold()}"

    async def window_limits(self) -> dict[str, int]:
        """The smallest prompt size (estimated tokens) each route is known to have rejected."""
        return dict((await self._snapshot()).get("windows", {}))

    async def note_window(self, key: RouteKey, tokens: int, *, fits: bool) -> None:
        """Learn from an answer: a rejected prompt lowers the route's known limit, one that fit lifts it."""
        name = self._window_name(key)
        known = (await self._snapshot()).get("windows", {}).get(name)
        if fits and (known is None or tokens < known) or not fits and known is not None and known <= tokens:
            return

        def change(state: dict) -> None:
            windows = state.setdefault("windows", {})
            if fits:
                windows.pop(name, None)
            else:
                windows[name] = min(int(tokens), windows.get(name, int(tokens)))

        await self._mutate(change)

    # ----- evaluation and ranking -------------------------------------

    @staticmethod
    def _cooldown_until(state: dict, route: _CatalogRoute) -> float:
        router_until = state["cooldowns"].get(f"router:{route.router}", 0.0)
        route_until = state["cooldowns"].get(
            f"route:{route.router}:{(route.upstream_id or '').casefold()}:{route.model_id.casefold()}", 0.0)
        pool_until = 0.0
        if route.quota_pool:
            pool_until = state["cooldowns"].get(f"pool:{route.router}:{route.quota_pool}", 0.0)
        # Pool names are router-local; different routers may still use the same upstream quota.
        upstream_until = 0.0
        if route.upstream_id:
            upstream = route.upstream_id.casefold()
            upstream_until = max((state["cooldowns"].get(f"upstream:{name}:{upstream}", 0.0)
                                  for name in router_settings.SOURCES
                                  if name != route.router or route.router == "omniroute"), default=0.0)
        return max(router_until, route_until, pool_until, upstream_until)

    @staticmethod
    def _recent(history: list[dict], now: float) -> list[dict]:
        return [item for item in history
                if item["kind"] != "learning" and now - OBSERVATION_TTL <= item.get("at", 0.0) <= now]

    @staticmethod
    def _recent_success(history: list[dict], now: float) -> bool:
        recent = Registry._recent(history, now)
        return bool(recent and recent[-1]["passed"])

    @staticmethod
    def _recent_stats(history: list[dict], now: float) -> tuple[bool, float, float]:
        recent = Registry._recent(history, now)
        if not recent:
            return False, 0.0, math.inf
        passed = [item for item in recent if item["passed"]]
        latencies = [item["total_ms"] if item["total_ms"] is not None else item["first_ms"]
                     for item in passed]
        latencies = [float(value) for value in latencies if value is not None]
        return bool(recent[-1]["passed"]), len(passed) / len(recent), (
            statistics.median(latencies) if latencies else math.inf)

    @staticmethod
    def _rank_key(key: RouteKey, history: list[dict], now: float) -> tuple:
        last_passed, success_rate, latency = Registry._recent_stats(history, now)
        return (0 if last_passed else 1, -success_rate, latency,
                key.router, key.model_id, key.upstream_id)

    @staticmethod
    def _first_token_median(history: list[dict], now: float) -> float:
        values = [float(item["first_ms"]) for item in Registry._recent(history, now)
                  if item["passed"] and item.get("first_ms") is not None]
        return statistics.median(values) if values else math.inf

    def _usage(self, key_id: str, history: list[dict], now: float) -> tuple[float, float]:
        """(last used, last answered) Unix times from chat history and in-memory picks; 0 when never."""
        chats = [item for item in self._recent(history, now) if item["kind"] == "chat"]
        used = max((item["at"] for item in chats), default=0.0)
        ok = max((item["at"] for item in chats if item["passed"]), default=0.0)
        return max(used, self._picked.get(key_id, 0.0)), ok

    def route_stats(self, key: RouteKey, history: list[dict], now: float) -> tuple[float, float, float, float]:
        """(success rate, first-token median ms, last used, last answered) for order_by_strategy."""
        _, rate, latency = self._recent_stats(history, now)
        first = self._first_token_median(history, now)
        return (rate, first if math.isfinite(first) else latency, *self._usage(_key_id(key), history, now))

    def note_pick(self, key: RouteKey) -> None:
        """Remember that a request just chose this route."""
        self._picked[_key_id(key)] = time.time()

    def first_token_hint(self, key: RouteKey) -> float | None:
        """Median first-token time (ms) seen when this route was last ranked, if any."""
        return self._first_token_ms.get(key)

    def _imported_tier(self, state: dict, key: RouteKey) -> str | None:
        item = state["imported"].get(_key_id(key))
        tier = item.get("tier") if isinstance(item, dict) else None
        return tier if tier in TIERS else None

    def _evaluate(self, state: dict, route: _CatalogRoute, now: float) -> dict:
        key = (RouteKey(route.router, route.model_id, route.upstream_id)
               if route.upstream_id is not None else None)
        service_tier = route.tier
        preferred_tier = named_tier(route.model_id, route.catalog_name)
        evidence = None
        key_id = None
        if key is not None:
            key_id = _key_id(key)
            candidate = state["evidence"].get(key_id)
            if isinstance(candidate, dict) and candidate.get("tier") in TIERS:
                evidence = candidate
        fingerprint = None
        if route.router in state.get("_fingerprints", {}):
            fingerprint = state["_fingerprints"][route.router]

        expired = True
        fingerprint_ok = False
        contradicted = False
        if evidence is not None:
            expired = now >= float(evidence["free_verified_until"])
            fingerprint_ok = fingerprint is not None and evidence["connection_fingerprint"] == fingerprint
            contradicted = (not route.available or route.free_state == "no"
                            or (service_tier is not None
                                and service_tier != (preferred_tier or evidence["tier"]))
                            or (route.upstream_id is not None and route.upstream_id != evidence["upstream_id"]))
        public_id = route.public_price_id
        public_current = now < self._pricing_checked_at + PRICING_TTL
        public_price = self._public_prices.get(public_id) if public_current else None
        price = route.free_state or public_price
        lookup_pending = bool(public_id and route.free_state is None and not public_current)
        # An imported free-verified tier assignment renews while the price lookup still says free; an assumed-free one
        # has no timer (the user's opt-in), and ends only when the route turns paid, disabled or changes connection.
        renewed = bool(expired and evidence is not None and evidence.get("imported") and not evidence["assumed"]
                       and price == "yes")
        manual = bool(evidence is not None and fingerprint_ok and (not expired or renewed) and not contradicted)
        if price == "no" or not route.available or not fingerprint or key is None:
            manual = False
        assignment_expired = bool(evidence is not None and expired and not renewed and fingerprint_ok
                                  and not contradicted and route.available and price != "no")
        tier = preferred_tier or service_tier or (evidence["tier"] if manual else None)
        verified = price != "no" and (manual and not evidence["assumed"] or route.exact and price == "yes")
        assumed_allowed = bool(route.exact and not lookup_pending and price is None and tier)
        imported_assumed = bool(manual and evidence and evidence.get("imported") and route.direct
                                and not lookup_pending and price is None and tier)
        approval = None
        if route.available and fingerprint and key and tier:
            imported = bool(evidence and evidence.get("imported"))
            if manual and not evidence["assumed"]:
                until = now + PRICING_TTL if renewed else evidence["free_verified_until"]
                approval = RouteEvidence(key, tier, fingerprint, until, imported=imported)
            if route.exact and price == "yes":
                until = now + PRICING_TTL if route.free_state == "yes" else self._pricing_checked_at + PRICING_TTL
                approval = RouteEvidence(key, tier, fingerprint, until)
            if manual and evidence["assumed"] and (assumed_allowed or imported_assumed):
                approval = RouteEvidence(key, tier, fingerprint, evidence["free_verified_until"],
                                         assumed=True, imported=imported)
        history = state["local"].get(key_id, []) if key_id is not None else []
        recent_success = self._recent_success(history, now)
        cooldown_until = self._cooldown_until(state, route)
        cooled = cooldown_until > now
        return {
            "approval": approval, "tier": tier, "history": history,
            "free_verified": bool(route.available and verified), "recent_success": recent_success,
            "cooled": cooled, "cooldown_until": cooldown_until,
            "qualified": bool(approval and recent_success),
            "smart_eligible": bool(approval and recent_success and not cooled),
            "pricing": "paid" if price == "no" else "verified" if verified else "assumed" if approval else "unknown",
            "pricing_source": OPENROUTER_PRICING_URL if public_current and public_id and route.free_state is None else None,
            "pricing_checked_at": self._pricing_checked_at if public_current and public_id and route.free_state is None else None,
            "lookup_pending": lookup_pending, "assumed_allowed": assumed_allowed,
            "assignment_expired": assignment_expired,
        }

    def _with_fingerprints(self, state: dict, discovery: _Discovery) -> dict:
        return {**state, "_fingerprints": discovery.fingerprints}

    # ----- public queries ---------------------------------------------

    async def list_candidates(self, *, cached: bool = False, include_unavailable: bool = False) -> list[dict]:
        rows, _ = await self.benchmark_candidates(cached=cached, include_unavailable=include_unavailable)
        return rows

    async def benchmark_candidates(self, *, include_assumed: bool = False,
                                   include_unavailable: bool = False, cached: bool = False) -> tuple[list[dict], dict[RouteKey, RouteEvidence]]:
        discovery = await self._discover(include_unavailable=include_unavailable, cached=cached)
        if cached:  # the price lookup may take seconds; the next answer has it
            self._tasks.add(task := asyncio.create_task(self._refresh_pricing(discovery)))
            task.add_done_callback(self._tasks.discard)
        else:
            await self._refresh_pricing(discovery)
        state = await self._snapshot()
        now = time.time()
        view = self._with_fingerprints(state, discovery)
        rows: list[dict] = []
        approvals: dict[RouteKey, RouteEvidence] = {}
        for route in discovery.routes.values():
            evaluated = self._evaluate(view, route, now)
            approval = evaluated["approval"]
            smart_imported = bool(approval and approval.imported)
            _, success_rate, median_latency = self._recent_stats(evaluated["history"], now)
            key = RouteKey(route.router, route.model_id, route.upstream_id) if route.upstream_id else None
            fingerprint = discovery.fingerprints.get(route.router)
            if (include_assumed and not approval and evaluated["assumed_allowed"]
                    and route.available and key and fingerprint):
                approval = RouteEvidence(key, evaluated["tier"], fingerprint, now + PRICING_TTL, assumed=True)
            if (not approval and route.direct and (route.exact or route.router in ("freellmapi", "opencode"))
                    and route.available and key and fingerprint and not evaluated["lookup_pending"]
                    and evaluated["pricing"] != "paid"):
                # A callable catalog ID is enough for measurement, not for selecting it in Smart.
                known_free = route.free_state == "yes" or evaluated["pricing"] == "verified"
                if known_free or include_assumed:
                    approval = RouteEvidence(key, evaluated["tier"], fingerprint, now + PRICING_TTL,
                                             assumed=not known_free, benchmark_only=True)
            if approval and not evaluated["cooled"] and (include_assumed or not approval.assumed):
                approvals[approval.key] = approval
            rows.append({
                "router": route.router, "model_id": route.model_id, "upstream_id": route.upstream_id,
                "tier": evaluated["tier"] or (self._imported_tier(state, key) if key else None),
                "benchmark_tier": evaluated["tier"], "exact": route.exact, "direct": route.direct,
                "catalog_name": route.catalog_name, "imported": smart_imported,
                "available": route.available, "free_verified": evaluated["free_verified"],
                "smart_eligible": evaluated["smart_eligible"], "qualified": evaluated["qualified"],
                "pricing": evaluated["pricing"],
                "pricing_source": evaluated["pricing_source"], "pricing_checked_at": evaluated["pricing_checked_at"],
                "pricing_lookup_pending": evaluated["lookup_pending"], "cooled": evaluated["cooled"],
                "assignment_expired": evaluated["assignment_expired"],
                "cooldown_until": evaluated["cooldown_until"], "assumed": bool(approval and approval.assumed),
                "recent_success_rate": success_rate,
                "median_latency_ms": median_latency if math.isfinite(median_latency) else None,
                **self._row_usage(key, evaluated["history"], now),
                "last_probe": max((item["at"] for item in evaluated["history"]
                                   if item["kind"] in ("probe", "learning", "import")), default=0),
            })
        rows.sort(key=lambda row: (row["router"], row["model_id"], row["upstream_id"] or ""))
        return rows, approvals

    def _row_usage(self, key: RouteKey | None, history: list[dict], now: float) -> dict:
        first = self._first_token_median(history, now)
        used, ok = self._usage(_key_id(key), history, now) if key else (0.0, 0.0)
        return {"first_token_ms": first if math.isfinite(first) else None, "last_used_at": used, "last_success_at": ok}

    async def eligible(self, tier: str, *, for_probe: bool = False) -> list[RouteEvidence]:
        if choice_of_public(f"freemodels-{tier}") is None or (for_probe and tier not in TIERS):
            return []
        # The catalog is cached for a few seconds: a request (and each failover) must not refetch every router.
        discovery = await self._discover(cached=True)
        await self._refresh_pricing(discovery)
        state = await self._snapshot()
        now = time.time()
        view = self._with_fingerprints(state, discovery)
        found: list[tuple[tuple, RouteEvidence]] = []
        stats: dict[RouteKey, tuple] = {}
        for route in discovery.routes.values():
            if not route.available or route.upstream_id is None:
                continue
            evaluated = self._evaluate(view, route, now)
            approval = evaluated["approval"]
            if not approval or evaluated["cooled"]:
                continue
            if not matches(tier, route.router, route.model_id, approval.tier,
                           allow_flat=approval.imported, catalog_name=route.catalog_name):
                continue
            if not for_probe and not evaluated["recent_success"]:
                continue
            rank = self._rank_key(approval.key, evaluated["history"], now)
            found.append(((approval.assumed, rank), approval))
            stats[approval.key] = self.route_stats(approval.key, evaluated["history"], now)
            first = self._first_token_median(evaluated["history"], now)
            if math.isfinite(first):
                self._first_token_ms[approval.key] = first
        found.sort(key=lambda item: item[0])  # a stable base order for ties
        ordered = order_by_strategy(strategy_of(tier), [value for _, value in found], lambda item: stats[item.key])
        return sorted(ordered, key=lambda item: item.assumed)  # verified-free routes stay ahead of assumed ones

    # ----- benchmark import -------------------------------------------

    def _parse_import(self, csv_text: str, now: float) -> tuple[list[dict], int]:
        if not isinstance(csv_text, str):
            raise ValueError("The import must be CSV text.")
        if "\x00" in csv_text or len(csv_text.encode("utf-8")) > MAX_IMPORT_BYTES:
            raise ValueError("The import is malformed or too large.")
        text = csv_text.lstrip("﻿")
        try:
            reader = csv.reader(io.StringIO(text), strict=True)
            try:
                header = next(reader)
            except StopIteration:
                raise ValueError("The import is empty.") from None
            headers = [cell.strip().lstrip("﻿").lower() for cell in header]
            if (not headers or any(not name for name in headers)
                    or len(set(headers)) != len(headers) or "id" not in headers or "status" not in headers):
                raise ValueError("The import header is malformed.")
            index = {name: position for position, name in enumerate(headers)}
            rows: list[dict] = []
            invalid = 0
            counted = 0
            for cells in reader:
                if not cells or all(not cell.strip() for cell in cells):
                    continue
                counted += 1
                if counted > MAX_IMPORT_ROWS:
                    raise ValueError("The import is too large.")
                if len(cells) != len(headers):
                    invalid += 1
                    continue
                def cell(name: str) -> str | None:
                    position = index.get(name)
                    return cells[position].strip() if position is not None else None
                model_id = cell("id") or ""
                if (not model_id or len(model_id) > 512 or re.search(r"\s", model_id)
                        or _CONTROL.search(model_id)):
                    invalid += 1
                    continue
                status = (cell("status") or "").lower()
                if status not in _IMPORT_STATUSES:
                    invalid += 1
                    continue
                tools_value = cell("tools")
                if tools_value:
                    tools_value = tools_value.lower()
                    if tools_value not in ("yes", "no"):
                        invalid += 1
                        continue
                else:
                    tools_value = None
                free_value = cell("free")
                if free_value:
                    free_value = free_value.lower()
                    if free_value not in ("yes", "likely", "no", "unknown"):
                        invalid += 1
                        continue
                else:
                    free_value = None
                seconds = None
                seconds_text = cell("seconds")
                if seconds_text:
                    try:
                        seconds = float(seconds_text)
                    except ValueError:
                        invalid += 1
                        continue
                    if not math.isfinite(seconds) or seconds < 0:
                        invalid += 1
                        continue
                if "http" in index and cell("http"):
                    try:
                        code = int(cell("http") or "")
                    except ValueError:
                        invalid += 1
                        continue
                    if code < 100 or code > 599:
                        invalid += 1
                        continue
                tested_at = float(now)
                tested_text = cell("tested_at")
                if "tested_at" in index:
                    if not tested_text:
                        invalid += 1
                        continue
                    try:
                        parsed = datetime.fromisoformat(tested_text.replace("Z", "+00:00"))
                        tested_at = float(parsed.timestamp())
                    except (ValueError, OverflowError, OSError):
                        invalid += 1
                        continue
                combo_text = (cell("combo") or cell("tier") or "").strip().lower()
                rows.append({
                    "model_id": model_id, "status": status,
                    "tier": combo_text if combo_text in TIERS else None,
                    "tools": tools_value, "free": free_value,
                    "seconds": seconds, "tested_at": tested_at,
                })
        except csv.Error:
            raise ValueError("The import CSV is malformed.") from None
        return rows, invalid

    async def _preview_or_apply(self, router: str, csv_text: str, apply: bool,
                                *, allow_assumed_smart: bool = False) -> dict:
        if router not in router_settings.SOURCES:
            raise ValueError("Unknown router.")
        now = time.time()
        rows, invalid = self._parse_import(csv_text, now)
        discovery = await self._discover()
        await self._refresh_pricing(discovery)
        routes = {model_id: route for (name, model_id), route in discovery.routes.items()
                  if name == router and route.available and route.upstream_id is not None}
        by_id_case = {model_id.casefold(): model_id for model_id in routes}
        by_catalog_name: dict[str, list[str]] = {}
        for model_id, route in routes.items():
            if router == "freellmapi" and route.direct and route.catalog_name:
                by_catalog_name.setdefault(route.catalog_name.casefold(), []).append(model_id)
        matching_rows = []
        for row in rows:
            target = row["model_id"] if row["model_id"] in routes else by_id_case.get(row["model_id"].casefold())
            if target is None and router == "freellmapi" and row["model_id"].startswith("custom:"):
                canonical = row["model_id"][len("custom:"):].partition("#")[0]
                ids = by_catalog_name.get(canonical.casefold(), [])
                if len(ids) != 1:
                    flat = canonical.replace("/", "").casefold()
                    ids = [model_id for model_id, route in routes.items()
                           if route.direct and model_id.casefold() == flat]
                if len(ids) == 1:
                    target = ids[0]
            if target is not None:
                matching_rows.append({**row, "model_id": target})
        matching = len(matching_rows)
        unmatched = len(rows) - matching
        if apply and matching_rows:
            imported_at = float(now)
            fingerprint = discovery.fingerprints.get(router)
            public_current = now < self._pricing_checked_at + PRICING_TTL
            prices = {}
            for model_id, route in routes.items():
                if route.free_state in ("yes", "no"):
                    prices[model_id] = route.free_state
                elif public_current and route.public_price_id:
                    prices[model_id] = self._public_prices.get(route.public_price_id)
                else:
                    prices[model_id] = None

            def apply_smart(state: dict, key: RouteKey, key_id: str, route: _CatalogRoute,
                            row: dict) -> None:
                if row["status"] != "ok" or row["tools"] != "yes" or row["free"] in (None, "no"):
                    return
                price = prices.get(row["model_id"])
                if price == "no":
                    return
                if price == "yes":
                    assumed = False
                elif allow_assumed_smart and row["free"] in ("yes", "likely", "unknown"):
                    assumed = True
                else:
                    return
                tested_at = float(row["tested_at"])
                total_ms = float(row["seconds"]) * 1000 if row["seconds"] is not None else None
                history = state["local"].setdefault(key_id, [])
                if not any(item.get("kind") == "import"
                           and abs(float(item.get("at", 0.0)) - tested_at) < 1e-6 for item in history):
                    history.append({"kind": "import", "passed": True, "first_ms": None,
                                    "total_ms": total_ms, "at": tested_at})
                    if len(history) > _MAX_HISTORY:
                        del history[:-_MAX_HISTORY]
                tier = named_tier(row["model_id"], route.catalog_name) or route.tier or row["tier"]
                if not fingerprint or tier not in TIERS:
                    return
                until = NO_EXPIRY if assumed else now + PRICING_TTL
                previous = state["evidence"].get(key_id)
                if (isinstance(previous, dict) and previous.get("upstream_id") == key.upstream_id
                        and previous.get("connection_fingerprint") == fingerprint
                        and previous.get("free_verified_until", 0.0) > now):
                    if not previous.get("assumed") and assumed:
                        return
                    if previous.get("tier") == tier:
                        until = max(until, float(previous["free_verified_until"]))
                state["evidence"][key_id] = {
                    "router": router, "model_id": row["model_id"],
                    "upstream_id": key.upstream_id, "tier": tier,
                    "connection_fingerprint": fingerprint,
                    "free_verified_until": float(until), "assumed": assumed, "imported": True,
                }

            def change(state: dict) -> None:
                for row in matching_rows:
                    route = routes[row["model_id"]]
                    key = RouteKey(router, row["model_id"], route.upstream_id or "")
                    key_id = _key_id(key)
                    existing = state["imported"].get(key_id)
                    if not (isinstance(existing, dict)
                            and float(existing.get("tested_at", 0.0)) > row["tested_at"]):
                        state["imported"][key_id] = {
                            "router": router, "model_id": row["model_id"],
                            "upstream_id": route.upstream_id, "source": router,
                            "tier": row["tier"], "status": row["status"],
                            "tools": row["tools"], "free": row["free"],
                            "seconds": row["seconds"], "tested_at": float(row["tested_at"]),
                            "imported_at": imported_at,
                        }
                    apply_smart(state, key, key_id, route, row)

            await self._mutate(change)
        return {"matching": matching, "unmatched": unmatched, "invalid": invalid, "catalog": len(routes)}

    async def preview_import(self, router: str, csv_text: str) -> dict:
        return await self._preview_or_apply(router, csv_text, apply=False)

    async def apply_import(self, router: str, csv_text: str, *, allow_assumed_smart: bool = False) -> dict:
        return await self._preview_or_apply(router, csv_text, apply=True,
                                            allow_assumed_smart=allow_assumed_smart)


# Example (non-blocking usage):
#   async def main(data_dir):
#       registry = Registry(data_dir)
#       fingerprint = await registry.connection_fingerprint("omniroute")
#       await registry.put_evidence(RouteEvidence(
#           key=RouteKey("omniroute", "openrouter/example:free", "openrouter"),
#           tier="heavy", connection_fingerprint=fingerprint, free_verified_until=time.time() + 3600))
#       routes = await registry.eligible("heavy", for_probe=True)
