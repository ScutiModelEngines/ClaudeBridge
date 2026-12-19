"""FreeModels catalog parsing.

Discovery only performs catalog GET requests (never a generation request) and
treats an unavailable or malformed answer as no routes. This module parses raw
catalog payloads into ``_CatalogRoute`` rows, resolving aliases against the
direct routes of the same router.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from src.freemodels_state import (
    TIERS,
    _ALIAS_TARGET_FIELDS,
    _COMBO_ID,
    _EXPLICIT_UPSTREAM_FIELDS,
    _NON_CHAT_KINDS,
    _POOL_FIELDS,
    _normalise_routes_payload,
    _number,
    _truthy,
    _valid_key_value,
)
from src.mcp_servers import router_settings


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
    if router == "omniroute":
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
        if _COMBO_ID.match(model_id) or model_id in combo_names:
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
        free_state = _catalog_free_state(row)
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
