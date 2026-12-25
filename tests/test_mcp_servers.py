"""The search MCP server, its router settings, the server switches and their web API."""
import asyncio
import functools
import json
import os
import subprocess
import sys

import httpx
import pytest

from src.app import build_app
from src.mcp_servers import catalog, router_calls, router_settings, search
from src.mcp_servers.router_settings import Router

ROUTER = Router("http://free", "k1")


def save(home, **entries):
    (home / "routers.json").write_text(json.dumps(entries), encoding="utf-8-sig")


def run_search(monkeypatch, handler, **fields):
    monkeypatch.setattr(search, "require_router", lambda: ROUTER)
    monkeypatch.setattr(search, "call", functools.partial(router_calls.call, transport=httpx.MockTransport(handler)))
    return asyncio.run(search.web_search("q", 2, **fields))[0].text


@pytest.mark.skipif(os.name != "nt", reason="DPAPI is Windows only")
def test_load_decrypts_a_key_saved_by_powershell(bridge_home):
    # CI runs tests from PowerShell 7, whose module path stops Windows PowerShell loading these cmdlets.
    environment = {name: value for name, value in os.environ.items() if name.upper() != "PSMODULEPATH"}
    blob = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "ConvertFrom-SecureString (ConvertTo-SecureString 'sk-test' -AsPlainText -Force)"],
        capture_output=True, text=True, check=True, env=environment).stdout.strip()
    save(bridge_home, freemodels={"url": "http://free:1/v1/", "key": blob})
    router = router_settings.load()
    assert (router.url, router.key) == ("http://free:1", "sk-test") and "sk-test" not in repr(router)
    save(bridge_home, freemodels={"url": "http://user:pw@free", "key": blob})
    assert router_settings.load() is None


def test_search_asks_freerouter_and_clips_what_it_found(monkeypatch):
    seen = []

    def handler(request):
        seen.append((str(request.url), request.headers["Authorization"], json.loads(request.content)))
        return httpx.Response(200, json={"results": [{"url": "u1", "title": "t", "snippet": "c" * 700}, {"title": "no url"}]})

    found = run_search(monkeypatch, handler, topic="news")
    assert found.count("c") >= 600 and "c" * 601 not in found and "no url" not in found
    assert seen == [("http://free/v1/search", "Bearer k1", {"query": "q", "max_results": 2, "topic": "news"})]


@pytest.mark.parametrize("answer, said", [
    (httpx.Response(401, text="secret body k1"), "FreeRouter: HTTP 401"),
    (httpx.Response(503, json={"error": {"message": "No connected provider offers Web search."}}),
     "FreeRouter: No connected provider offers Web search."),
    (httpx.Response(404, json={"error": {"message": "Not found"}}), "Update FreeRouter"),
    (httpx.Response(200, json={"results": []}), "FreeRouter: unusable reply"),
    (httpx.Response(200, text="<html>"), "FreeRouter: unreadable reply"),
])
def test_a_failed_search_says_why_without_the_answer(monkeypatch, answer, said):
    with pytest.raises(Exception, match=said) as failure:
        run_search(monkeypatch, lambda request: answer)
    assert "secret" not in str(failure.value)


def test_switch_decides_the_claude_arguments(bridge_home):
    assert catalog.claude_args("freemodels") == []  # nothing saved
    assert catalog.states()[0]["problem"]
    save(bridge_home, freemodels={"url": "http://free", "key": "blob"})
    mcp, disallowed = catalog.claude_args("freemodels")
    entry = json.loads((bridge_home / "mcp-freemodels.json").read_text())["mcpServers"]["claudebridge-search"]
    assert mcp == f"--mcp-config={bridge_home / 'mcp-freemodels.json'}" and disallowed == "--disallowedTools=WebSearch"
    assert entry["args"] == ["-m", "src.mcp_servers.search"] and entry["command"] == sys.executable
    assert catalog.claude_args("codex") == []
    catalog.set_enabled("search", False)
    assert catalog.claude_args("freemodels") == [] and catalog.states()[0]["enabled"] is False
    catalog.set_enabled("image", True)
    assert catalog.claude_args("codex") == [f"--mcp-config={bridge_home / 'mcp-codex.json'}"]
    assert list(json.loads((bridge_home / "mcp-codex.json").read_text())["mcpServers"]) == ["claudebridge-image"]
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
