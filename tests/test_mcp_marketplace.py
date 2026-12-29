"""MCP marketplace: catalog parsing and cache, README config extraction, connect endpoint."""
import asyncio
import json

import httpx

from src.app import build_app
from src.mcp_servers import catalog, marketplace, own_servers

CATALOG = """# Awesome

## Server Implementations

### 🔗 <a name="aggregators"></a>Aggregators

- [actimod/onaa-protocol](https://github.com/actimod/onaa-protocol) [![actimod/onaa-protocol MCP server](https://glama.ai/x/score.svg)](https://glama.ai/x) 🐍 ☁️ - Find stores where AI agents reach checkout.
- [not-github/thing](https://example.com/thing) 🐍 - Skipped.

### 🗄️ <a name="databases"></a>Databases

- [Foo/bar](https://github.com/Foo/bar) 🎖️ 📇 🏠 🍎 🪟 🐧 - Build things.

## Frameworks

- [x/y](https://github.com/x/y) - Not a server.
"""
README_JSON = """
## Install

```json
{"mcpServers": {"demo": {"command": "npx", "args": ["-y", "demo-mcp"],
  "env": {"DEMO_TOKEN": "your_token_here", "DEMO_PORT": "3000"}}}}
```
"""


def test_parse_catalog_reads_categories_flags_and_descriptions():
    servers = marketplace.parse_catalog(CATALOG)
    assert [each["repo"] for each in servers] == ["actimod/onaa-protocol", "Foo/bar"]
    first, second = servers
    assert first["category"] == "Aggregators" and first["flags"] == ["🐍", "☁️"]
    assert first["description"] == "Find stores where AI agents reach checkout."
    assert second["category"] == "Databases" and second["flags"] == ["🎖️", "📇", "🏠", "🍎", "🪟", "🐧"]


def test_extract_config_from_json_command_and_url_and_text():
    fields = marketplace.extract_config(README_JSON)
    assert fields == {"kind": "command", "command": "npx", "args": ["-y", "demo-mcp"],
                      "secrets": {"DEMO_TOKEN": "", "DEMO_PORT": "3000"}}
    url = '```json\n{"mcpServers": {"x": {"url": "https://example.test/mcp", "headers": {"Authorization": "Bearer <key>"}}}}\n```'
    assert marketplace.extract_config(url) == {"kind": "http", "url": "https://example.test/mcp", "secrets": {"Authorization": ""}}
    assert marketplace.extract_config("Run `npx -y @acme/mcp-server` first.") == {
        "kind": "command", "command": "npx", "args": ["-y", "@acme/mcp-server"], "secrets": {}}
    assert marketplace.extract_config("Use `uvx mcp-server-fetch`.") == {
        "kind": "command", "command": "uvx", "args": ["mcp-server-fetch"], "secrets": {}}
    assert marketplace.extract_config("Connect to `https://example.test/sse`.") == {
        "kind": "sse", "url": "https://example.test/sse", "secrets": {}}
    assert marketplace.extract_config("Nothing to install here.") is None


def test_extract_config_hints_secret_names_when_the_config_names_none():
    http = '```json\n{"mcpServers": {"x": {"url": "https://api.example.test/mcp/"}}}\n```\nSend `Authorization: Bearer <token>`.'
    assert marketplace.extract_config(http)["secrets"] == {"Authorization": ""}
    command = '```json\n{"mcpServers": {"x": {"command": "npx", "args": ["-y", "demo"]}}}\n```\nSet `DEMO_API_KEY` and `DEMO_TOKEN`.'
    assert marketplace.extract_config(command)["secrets"] == {"DEMO_API_KEY": "", "DEMO_TOKEN": ""}


def _transport(calls: list[str]):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if str(request.url) == marketplace.CATALOG_URL:
            return httpx.Response(200, text=CATALOG)
        if str(request.url) == marketplace.README_URL.format(repo="Foo/bar"):
            return httpx.Response(200, text=README_JSON)
        if str(request.url) == marketplace.README_URL.format(repo="demo/full"):
            return httpx.Response(200, text='```json\n{"mcpServers": {"d": {"command": "npx", "args": ["-y", "d-mcp"]}}}\n```')
        if str(request.url) == marketplace.README_URL.format(repo="demo/plain"):
            return httpx.Response(200, text="Run `npx -y acme-mcp-server`.")
        return httpx.Response(404)
    return httpx.MockTransport(handle)


def test_browse_caches_the_catalog_and_filters_offline(monkeypatch, bridge_home):
    calls: list[str] = []
    monkeypatch.setattr(marketplace, "_client", lambda: httpx.AsyncClient(transport=_transport(calls)))

    async def run():
        first = await marketplace.browse("")
        second = await marketplace.browse("stores", "Aggregators")
        third = await marketplace.browse("", "Databases")
        return first, second, third

    first, second, third = asyncio.run(run())
    assert first["total"] == 2 and first["categories"] == ["Aggregators", "Databases"] and first["fetched_at"]
    assert [each["repo"] for each in second["servers"]] == ["actimod/onaa-protocol"]
    assert [each["repo"] for each in third["servers"]] == ["Foo/bar"]
    assert len(calls) == 1  # the later calls read the saved catalog
    assert (bridge_home / "mcp-catalog.json").is_file()


def test_connect_adds_a_complete_config_and_returns_prefill_when_a_value_is_needed(monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(marketplace, "_client", lambda: httpx.AsyncClient(transport=_transport(calls)))

    async def run():
        app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))
        headers = {"X-Bridge-UI": "1"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654", headers=headers) as client:
            added = await client.post("/web/api/mcp/marketplace/connect", json={"repo": "demo/full"})
            needed = await client.post("/web/api/mcp/marketplace/connect", json={"repo": "Foo/bar"})
            missing = await client.post("/web/api/mcp/marketplace/connect", json={"repo": "demo/none"})
            bad = await client.post("/web/api/mcp/marketplace/connect", json={"repo": "../etc"})
            return added, needed, missing, bad

    added, needed, missing, bad = asyncio.run(run())
    assert added.status_code == 200 and added.json()["added"] is True
    names = [row["id"] for row in added.json()["servers"] if row["group"] == "own"]
    assert names == ["full"] and own_servers.load()["full"]["strategy"] == "priority"
    assert needed.json()["added"] is False
    prefill = needed.json()["prefill"]
    assert prefill["name"] == "bar" and prefill["repo_url"] == "https://github.com/Foo/bar"
    assert prefill["fields"]["command"] == "npx" and prefill["fields"]["secrets"]["DEMO_TOKEN"] == ""
    assert missing.json()["prefill"]["fields"] is None
    assert bad.status_code == 400


def test_connect_adds_a_text_command_and_sanitizes_the_name(monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(marketplace, "_client", lambda: httpx.AsyncClient(transport=_transport(calls)))

    async def run():
        app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))
        headers = {"X-Bridge-UI": "1"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654", headers=headers) as client:
            return await client.post("/web/api/mcp/marketplace/connect", json={"repo": "demo/plain"})

    answer = asyncio.run(run())
    assert answer.json()["added"] is True
    saved = own_servers.load()["plain"]
    assert saved["command"] == "npx" and saved["args"] == ["-y", "acme-mcp-server"]
    assert catalog.states()[0]["group"] == "built-in"
