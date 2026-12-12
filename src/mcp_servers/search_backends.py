"""Search across the routers with fallback: OmniRoute then FreeLLMAPI."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Literal

import httpx

from src.mcp_servers.router_settings import Router

MAX_SNIPPET = 600
TOTAL_TIMEOUT = 55.0


@dataclass(frozen=True)
class Hit:
    """A single search result, safe to display."""

    title: str
    url: str
    snippet: str


class SearchFailed(Exception):
    """Every router failed; the message names routers and short reasons only."""


def _build_request(
    router: Router, query: str, max_results: int, topic: Literal["general", "news"]
) -> tuple[str, dict[str, str], dict]:
    """Build the URL, headers and JSON body for one router in its own field names."""
    headers = {"Authorization": f"Bearer {router.key}"}
    if router.name == "omniroute":
        body = {
            "query": query,
            "max_results": max_results,
            "search_type": "news" if topic == "news" else "web",
            "time_range": "day" if topic == "news" else "any",
        }
    else:  # freellmapi
        body = {
            "query": query,
            "max_results": max_results,
            "topic": topic,
        }
    return f"{router.url}/v1/search", headers, body


def _parse_omniroute(payload: object, max_results: int) -> list[Hit]:
    """Parse OmniRoute's {results: [{title, url, snippet, ...}]} into Hits."""
    return _parse_hits(payload, max_results, snippet_field="snippet")


def _parse_freellmapi(payload: object, max_results: int) -> list[Hit]:
    """Parse FreeLLMAPI's {results: [{title, url, content, ...}]} into Hits."""
    return _parse_hits(payload, max_results, snippet_field="content")


def _parse_hits(payload: object, max_results: int, snippet_field: str) -> list[Hit]:
    """Shared pure parsing: skip url-less hits, clip snippets to 600 chars."""
    if not isinstance(payload, dict):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        return []
    hits: list[Hit] = []
    for item in results:
        if len(hits) >= max_results:
            break
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not url:
            continue
        title = str(item.get("title") or "")
        snippet = str(item.get(snippet_field) or "")[:MAX_SNIPPET]
        hits.append(Hit(title=title, url=str(url), snippet=snippet))
    return hits


async def search(
    routers: list[Router],
    query: str,
    max_results: int,
    topic: Literal["general", "news"],
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, list[Hit]]:
    """Try the routers in order, returning the first router with usable results."""
    if not routers:
        raise SearchFailed("no routers to search")
    deadline = time.monotonic() + TOTAL_TIMEOUT
    reasons: list[str] = []
    parsers = {
        "omniroute": _parse_omniroute,
        "freellmapi": _parse_freellmapi,
    }
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False
    ) as client:
        for index, router in enumerate(routers):
            # An equal share of the time left, so a hanging router cannot use up the next one's.
            share = (deadline - time.monotonic()) / (len(routers) - index)
            if share <= 0:
                break
            try:
                url, headers, body = _build_request(router, query, max_results, topic)
                response = await asyncio.wait_for(
                    client.post(url, headers=headers, json=body, timeout=share), share
                )
            except (httpx.HTTPError, httpx.InvalidURL, TimeoutError):
                reasons.append(f"{router.name}: connection error")
                continue
            if not response.is_success:
                reasons.append(f"{router.name}: HTTP {response.status_code}")
                continue
            try:
                payload = response.json()
            except ValueError:
                reasons.append(f"{router.name}: unreadable reply")
                continue
            parser = parsers.get(
                router.name, lambda payload, n: _parse_hits(payload, n, "snippet")
            )
            hits = parser(payload, max_results)
            if not hits:
                reasons.append(f"{router.name}: empty results")
                continue
            return router.name, hits
    detail = "; ".join(reasons) if reasons else "all routers failed"
    raise SearchFailed(f"search failed: {detail}")
