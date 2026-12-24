"""Live check of the Codex backend: `uv run python -m tools.probe [model]`. Costs plan quota.

Prints the HTTP status, event types and error text only. Never prints tokens or answers.
"""
import asyncio
import sys

import httpx

from src.auth import AuthStore
from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.request_map import to_codex
from src.sse import sse_events
from src.upstream import CodexClient


async def probe(model: str) -> int:
    payload, _ = to_codex({
        "model": model, "output_config": {"effort": "low"},
        "messages": [{"role": "user", "content": "Call the ping tool."}],
        "tools": [{"name": "ping", "description": "Answers pong.", "input_schema": {"type": "object", "properties": {}}}]})
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=300)) as http:
        try:
            response = await CodexClient(AuthStore(bridge_dir(), http), http).open(payload, None)
            try:
                print(f"{model}: HTTP {response.status_code}")
                async for event in sse_events(response):
                    item = (event.get("item") or {}).get("type", "")
                    error = (event.get("response") or {}).get("error") or event.get("error") or ""
                    print(" ", event.get("type"), item, error)
            finally:
                await response.aclose()
        except (BridgeError, httpx.HTTPError) as error:
            print(f"{model}: HTTP {getattr(error, 'status', '-')}: {error}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(probe(sys.argv[1] if len(sys.argv) > 1 else "gpt-6.1-sol")))
