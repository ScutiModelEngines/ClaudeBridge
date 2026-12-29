"""Public API marketplace: offline catalog of the public-apis README."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx

from .mcp_servers.router_settings import bridge_dir

CATALOG_URL = "https://raw.githubusercontent.com/public-apis/public-apis/master/README.md"
_ROW = re.compile(r"^\|\s*\[([^\]]+)\]\((https?://[^)\s]+)\)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|([^|]*)\|\s*$")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, follow_redirects=True)


def cache_file() -> Path:
    return bridge_dir() / "api-catalog.json"


def _category(line: str) -> str:
    text = re.sub(r"<a [^>]*></a>", "", line[4:])
    return re.sub(r"^[^A-Za-z0-9]+", "", text).strip()


def parse_catalog(markdown: str) -> list[dict]:
    apis: list[dict] = []
    section = ""
    category = ""
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if section != "Index":
            continue
        if line.startswith("### "):
            category = _category(line)
            continue
        match = _ROW.match(line)
        if not match:
            continue
        name, url, description, auth, https, cors = (part.strip() for part in match.groups())
        apis.append({"name": name, "url": url, "description": description, "auth": auth.strip("` "),
                     "https": https, "cors": cors, "category": category})
    return apis


def cached() -> dict | None:
    try:
        data = json.loads(cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("apis"), list):
        return None
    return data


async def _download(url: str) -> str:
    async with _client() as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text


async def refresh() -> dict:
    apis = parse_catalog(await _download(CATALOG_URL))
    if not apis:
        raise ValueError("The API catalog is empty or changed its format.")
    data = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "apis": apis}
    bridge_dir().mkdir(parents=True, exist_ok=True)
    tmp = cache_file().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(cache_file())
    return data


async def browse(q: str = "", category: str = "", auth: str = "", limit: int = 100) -> dict:
    data = cached()
    if data is None:
        data = await refresh()
    apis = data["apis"]
    tokens = [token.casefold() for token in q.split() if token]
    wanted_auth = auth.casefold()
    picked = []
    for api in apis:
        if category and api.get("category") != category:
            continue
        if wanted_auth and str(api.get("auth", "")).casefold() != wanted_auth:
            continue
        if tokens:
            haystack = " ".join(str(api.get(key, "")) for key in ("name", "url", "description", "auth", "category")).casefold()
            if not all(token in haystack for token in tokens):
                continue
        picked.append(api)
    return {"categories": sorted({api.get("category", "") for api in apis if api.get("category")}),
            "auths": sorted({str(api.get("auth", "")) for api in apis if api.get("auth")}),
            "apis": picked[:limit], "total": len(picked), "fetched_at": data["fetched_at"]}
