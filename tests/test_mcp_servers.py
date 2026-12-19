"""The search MCP server, its router settings, the server switches and their web API."""
import asyncio
import json
import os
import subprocess
import sys

import httpx
import pytest

from src.app import build_app
from src.mcp_servers import catalog, router_settings, search_backends
from src.mcp_servers.router_settings import Router

ROUTERS = [Router("omniroute", "http://omni", "k1"), Router("freellmapi", "http://free", "k2")]


def save(home, **entries):
    (home / "routers.json").write_text(json.dumps(entries), encoding="utf-8-sig")


def run_search(handler, routers=ROUTERS, topic="general"):
    return asyncio.run(search_backends.search(routers, "q", 2, topic, httpx.MockTransport(handler)))


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows only")
def test_load_decrypts_a_key_saved_by_powershell(bridge_home):
    # CI runs tests from PowerShell 7, whose module path stops Windows PowerShell loading these cmdlets.
    environment = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}
    blob = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "ConvertFrom-SecureString (ConvertTo-SecureString 'sk-test' -AsPlainText -Force)"],
        capture_output=True, text=True, check=True, env=environment).stdout.strip()
    save(bridge_home, omniroute={"url": "http://omni:1/v1/", "key": blob},
         freellmapi={"url": "http://user:pw@free", "key": blob})
    routers = router_settings.load()
    assert [(r.name, r.url, r.key) for r in routers] == [("omniroute", "http://omni:1", "sk-test")]
    assert "sk-test" not in repr(routers)


def test_each_router_gets_its_own_fields_and_the_next_one_answers_after_a_failure():
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers["Authorization"], json.loads(request.content)))
        if request.url.host == "omni":
            return httpx.Response(500)
        return httpx.Response(200, json={"results": [{"url": "u1", "title": "t", "content": "c" * 700},
                                                     {"title": "no url"}]})

    name, hits = run_search(handler, topic="news")
    assert name == "freellmapi" and [len(hit.snippet) for hit in hits] == [600]
    assert seen[0][1] == "Bearer k1" and seen[0][2]["search_type"] == "news"
    assert seen[1][1] == "Bearer k2" and seen[1][2] == {"query": "q", "max_results": 2, "topic": "news"}


def test_a_hanging_router_leaves_time_for_the_next(monkeypatch):
    monkeypatch.setattr(search_backends, "TOTAL_TIMEOUT", 0.4)

    async def handler(request):
        if request.url.host == "omni":
            await asyncio.sleep(5)
        return httpx.Response(200, json={"results": [{"url": "u", "content": "c"}]})

    assert run_search(handler)[0] == "freellmapi"


def test_failure_names_the_routers_without_keys_or_bodies():
    with pytest.raises(search_backends.SearchFailed) as failure:
        run_search(lambda request: httpx.Response(401, text="secret body k1"))
    assert str(failure.value) == "search failed: omniroute: HTTP 401; freellmapi: HTTP 401"


def test_switch_decides_the_claude_arguments(bridge_home):
    assert catalog.claude_args("omniroute") == []  # nothing saved
    assert catalog.states()[0]["problem"]
    save(bridge_home, omniroute={"url": "http://omni", "key": "blob"})
    mcp, disallowed = catalog.claude_args("omniroute")
    entry = json.loads((bridge_home / "mcp-omniroute.json").read_text())["mcpServers"]["claudebridge-search"]
    assert mcp == f"--mcp-config={bridge_home / 'mcp-omniroute.json'}" and disallowed == "--disallowedTools=WebSearch"
    assert entry["args"] == ["-m", "src.mcp_servers.search"] and entry["command"] == sys.executable
    assert catalog.claude_args("codex") == []
    catalog.set_enabled("search", False)
    assert catalog.claude_args("omniroute") == [] and catalog.states()[0]["enabled"] is False
    with pytest.raises(KeyError):
        catalog.set_enabled("nope", True)


def test_the_server_lists_its_tool_over_stdio():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "src.mcp_servers.search"],
                                           env={"PYTHONPATH": str(catalog.ROOT),
                                                "BRIDGE_AUTH_DIR": os.environ["BRIDGE_AUTH_DIR"]})
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                answer = await session.call_tool("web_search", {"query": "x"})
        return tools, answer

    tools, answer = asyncio.run(asyncio.wait_for(run(), 30))
    assert [tool.name for tool in tools.tools] == ["web_search"]
    assert "setup.bat routers" in answer.content[0].text


def test_the_api_lists_and_switches_servers(tmp_path):
    async def run():
        app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:29654") as client:
            header = {"X-Bridge-UI": "1"}
            listed = await client.get("/web/api/mcp")
            off = await client.put("/web/api/mcp/search", json={"enabled": False}, headers=header)
            codes = [(await client.put(path, json=body, headers=headers)).status_code for path, body, headers in (
                ("/web/api/mcp/search", {"enabled": False}, {}),
                ("/web/api/mcp/search", {"enabled": "no"}, header),
                ("/web/api/mcp/nope", {"enabled": True}, header))]
        return listed, off, codes

    listed, off, codes = asyncio.run(run())
    assert listed.json()["servers"][0]["enabled"] is True
    assert off.json()["servers"][0]["enabled"] is False
    assert codes[0] in (400, 403) and codes[1:] == [400, 404]
