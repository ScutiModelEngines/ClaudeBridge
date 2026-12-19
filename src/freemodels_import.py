"""FreeModels benchmark CSV import: parse, preview and apply."""
from __future__ import annotations

import csv
import io
import math
import re
import time
from datetime import datetime

from src.freemodels_catalog import _CatalogRoute
from src.freemodels_choices import named_tier
from src.freemodels_state import (
    MAX_IMPORT_BYTES,
    MAX_IMPORT_ROWS,
    PRICING_TTL,
    TIERS,
    RouteKey,
    _CONTROL,
    _IMPORT_STATUSES,
    _MAX_HISTORY,
    _key_id,
)
from src.mcp_servers import router_settings


class CsvImporter:
    # shortcut: reads Registry privates, promote to a public API if a second consumer appears
    def __init__(self, registry) -> None:
        self._registry = registry

    def parse_import(self, csv_text: str, now: float) -> tuple[list[dict], int]:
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
        if router not in router_settings.ROUTERS:
            raise ValueError("Unknown router.")
        now = time.time()
        rows, invalid = self.parse_import(csv_text, now)
        discovery = await self._registry._discover()
        await self._registry._refresh_pricing(discovery)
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
            public_current = now < self._registry._pricing_checked_at + PRICING_TTL
            prices = {}
            for model_id, route in routes.items():
                if route.free_state in ("yes", "no"):
                    prices[model_id] = route.free_state
                elif public_current and route.public_price_id:
                    prices[model_id] = self._registry._public_prices.get(route.public_price_id)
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
                until = now + PRICING_TTL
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

            await self._registry._mutate(change)
        return {"matching": matching, "unmatched": unmatched, "invalid": invalid}

    async def preview(self, router: str, csv_text: str) -> dict:
        return await self._preview_or_apply(router, csv_text, apply=False)

    async def apply(self, router: str, csv_text: str, *, allow_assumed_smart: bool = False) -> dict:
        return await self._preview_or_apply(router, csv_text, apply=True,
                                            allow_assumed_smart=allow_assumed_smart)
