"""MCP servers the user added, the presets, and how Claude Code gets both."""
import asyncio
import json
import subprocess
import sys

import httpx
import pytest

from src.app import build_app
from src.mcp_servers import catalog, own_servers, presets

ECHO = "import os, sys; print(sys.stdin.read() + os.environ['TOKEN'] + sys.argv[1])"


def config(home, provider="codex"):
    return json.loads((home / f"mcp-{provider}.json").read_text())["mcpServers"]


def test_a_command_server_reaches_every_provider_and_keeps_its_secret_out_of_files(bridge_home):
    catalog.add_own("notes", {"kind": "command", "command": sys.executable, "args": ["-c", ECHO, "a b"], "secrets": {"TOKEN": "s3cret"}})
    for provider in ("codex", "freemodels"):  # FreeRouter is not set up
        assert catalog.claude_args(provider) == [f"--mcp-config={bridge_home / f'mcp-{provider}.json'}"]
    entry = config(bridge_home)["notes"]
    assert not any("s3cret" in file.read_text() for file in bridge_home.iterdir() if file.is_file())
    assert "s3cret" not in json.dumps(catalog.states())
    done = subprocess.run([entry["command"], *entry["args"]], input="in-", capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "in-s3creta b", done.stderr
    catalog.set_enabled("notes", False)
    assert catalog.claude_args("codex") == []


def test_a_url_server_gets_its_headers_from_the_helper(bridge_home):
    catalog.add_own("web", {"kind": "http", "url": "https://example.test/mcp", "secrets": {"Authorization": "Bearer k"}})
    catalog.claude_args("codex")
    entry = config(bridge_home)["web"]
    assert (entry["type"], entry["url"]) == ("http", "https://example.test/mcp")
    done = subprocess.run(entry["headersHelper"], shell=True, capture_output=True, text=True, timeout=30)
    assert json.loads(done.stdout) == {"Authorization": "Bearer k"}


def test_an_empty_value_keeps_the_saved_one_and_removal_forgets_the_switch(bridge_home):
    fields = {"kind": "http", "url": "https://example.test/mcp", "secrets": {"Key": "one"}}
    catalog.add_own("web", fields)
    own_servers.change("web", {**fields, "secrets": {"Key": "", "X-More": "two"}})
    assert own_servers.opened_secrets(own_servers.load()["web"]) == {"Key": "one", "X-More": "two"}
    with pytest.raises(ValueError, match="value for Key"):  # a header value never becomes a variable
        own_servers.change("web", {"kind": "command", "command": "npx", "secrets": {"Key": ""}})
    catalog.remove_own("web")
    assert "web" not in json.loads((bridge_home / "mcp.json").read_text())


@pytest.mark.parametrize("name, fields", [
    ("search", {"kind": "command", "command": "npx"}),
    ("Roblox-Studio", {"kind": "command", "command": "npx"}),
    ("a b", {"kind": "command", "command": "npx"}),
    ("x", {"kind": "command", "command": " "}),
    ("x", {"kind": "http", "url": "file:///etc/passwd"}),
    ("x", {"kind": "http", "url": "https://me:pw@example.test"}),
    ("x", {"kind": "http", "url": "https://example.test", "secrets": {"X-Key": "a\r\nB: c"}}),
    ("x", {"kind": "command", "command": "npx", "secrets": {"NEW": ""}}),
])
def test_a_bad_server_is_refused(name, fields):
    with pytest.raises(ValueError):
        catalog.add_own(name, fields)
    assert own_servers.load() == {}


def test_a_broken_file_is_not_overwritten(bridge_home):
    (bridge_home / "own-mcp.json").write_text("{broken")
    with pytest.raises(ValueError):
        catalog.add_own("x", {"kind": "command", "command": "npx"})
    assert (bridge_home / "own-mcp.json").read_text() == "{broken"
    assert catalog.claude_args("codex") == []


def test_roblox_studio_starts_off_and_needs_its_launcher(bridge_home, tmp_path, monkeypatch):
    monkeypatch.setattr(presets, "available", lambda: presets.PRESETS)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    def row():
        return next(each for each in catalog.states() if each["id"] == "roblox-studio")

    assert row()["enabled"] is False and "Manage MCP Servers" in row()["problem"]
    catalog.set_enabled("roblox-studio", True)
    assert catalog.claude_args("codex") == []
    launcher = tmp_path / "Roblox" / "mcp.bat"
    launcher.parent.mkdir()
    launcher.touch()
    assert row()["problem"] is None
    catalog.claude_args("codex")
    assert config(bridge_home)["roblox-studio"] == {"command": "cmd.exe", "args": ["/c", str(launcher)]}


def test_an_old_entry_reads_as_one_account_and_new_ones_keep_several(bridge_home):
    legacy = {"web": {"kind": "http", "url": "https://example.test/mcp", "secrets": {"Key": own_servers.protect("one")}}}
    (bridge_home / "own-mcp.json").write_text(json.dumps(legacy))
    assert own_servers.accounts_of(own_servers.load()["web"])[0]["name"] == "Default"
    assert own_servers.opened_secrets(own_servers.load()["web"]) == {"Key": "one"}
    fields = {"kind": "http", "url": "https://example.test/mcp", "strategy": "round-robin",
              "accounts": [{"name": "Personal", "secrets": {"Key": "one"}}, {"name": "Work", "secrets": {"Key": "two"}}]}
    own_servers.change("web", fields)
    saved = own_servers.load()["web"]
    assert [account["name"] for account in own_servers.accounts_of(saved)] == ["Personal", "Work"]
    assert own_servers.rows()[0]["strategy"] == "round-robin" and own_servers.rows()[0]["accounts"][1]["secrets"] == ["Key"]
    # an empty value keeps the saved one of the same account, and a duplicate account name is refused
    own_servers.change("web", {**fields, "accounts": [{"name": "Personal", "secrets": {"Key": ""}}, {"name": "Work", "secrets": {"Key": "new"}}]})
    accounts = own_servers.accounts_of(own_servers.load()["web"])
    assert own_servers.opened_account(accounts[0]) == {"Key": "one"} and own_servers.opened_account(accounts[1]) == {"Key": "new"}
    with pytest.raises(ValueError, match="named"):
        own_servers.change("web", {**fields, "accounts": [{"name": "A", "secrets": {"Key": "1"}}, {"name": "a", "secrets": {"Key": "2"}}]})


def test_priority_uses_the_first_account_and_round_robin_rotates_each_start(bridge_home):
    echo = "import os, sys; print(sys.stdin.read() + os.environ['TOKEN'])"
    fields = {"kind": "command", "command": sys.executable, "args": ["-c", echo], "strategy": "priority",
              "accounts": [{"name": "One", "secrets": {"TOKEN": "1"}}, {"name": "Two", "secrets": {"TOKEN": "2"}}]}
    catalog.add_own("notes", fields)
    for _ in range(2):
        assert own_servers.opened_account(own_servers.choose_account("notes", own_servers.load()["notes"])) == {"TOKEN": "1"}
    fields["strategy"] = "round-robin"
    catalog.add_own("rr", fields)
    catalog.claude_args("codex")
    entry = config(bridge_home)["rr"]
    seen = [subprocess.run([entry["command"], *entry["args"]], input="x", capture_output=True, text=True, timeout=30).stdout.strip()
            for _ in range(3)]
    assert seen == ["x1", "x2", "x1"]


def test_rows_shows_the_account_round_robin_will_use_next(bridge_home):
    fields = {"kind": "http", "url": "https://example.test/mcp", "strategy": "round-robin",
              "accounts": [{"name": "One", "secrets": {"Key": "1"}}, {"name": "Two", "secrets": {"Key": "2"}}]}
    catalog.add_own("web", fields)
    assert own_servers.rows()[0]["next_account"] == "One"
    own_servers.choose_account("web", own_servers.load()["web"])
    assert own_servers.rows()[0]["next_account"] == "Two"


def test_concurrent_round_robin_starts_each_get_their_own_turn(bridge_home):
    from collections import Counter
    from concurrent.futures import ThreadPoolExecutor
    fields = {"kind": "command", "command": sys.executable, "args": ["-c", "pass"], "strategy": "round-robin",
              "accounts": [{"name": "One", "secrets": {"TOKEN": "1"}}, {"name": "Two", "secrets": {"TOKEN": "2"}}]}
    catalog.add_own("rr", fields)
    entry = own_servers.load()["rr"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        picked = list(pool.map(lambda _: own_servers.choose_account("rr", entry)["name"], range(8)))
    assert Counter(picked) == {"One": 4, "Two": 4}


def test_the_api_adds_changes_and_removes(tmp_path):
    async def run():
        app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654",
                                     headers={"X-Bridge-UI": "1"}) as client:
            server = {"kind": "http", "url": "https://example.test/mcp", "secrets": {"X-Key": "hidden"}}
            return [await client.post("/web/api/mcp", json={"name": "web", **server}),
                    await client.post("/web/api/mcp", json={"name": "web", **server}),
                    await client.put("/web/api/mcp/web/server", json={**server, "url": "https://b.test"}),
                    await client.put("/web/api/mcp/nope/server", json=server),
                    await client.delete("/web/api/mcp/web"),
                    await client.delete("/web/api/mcp/search")]

    answers = asyncio.run(run())
    assert [answer.status_code for answer in answers] == [200, 400, 200, 404, 200, 404]
    assert "hidden" not in "".join(answer.text for answer in answers)
    own = [[row["url"] for row in answers[index].json()["servers"] if row["group"] == "own"] for index in (0, 2, 4)]
    assert own == [["https://example.test/mcp"], ["https://b.test"], []]
