import asyncio
import json
import os
import re
from pathlib import Path

import httpx
import pytest

from src.errors import BridgeError
from src.ui.conversations.transcript import read_head, saved_history
from src.ui.sandbox import connection, forge_settings
from src.ui.sandbox.connection import _entry, _failure, _said, _ssh_arguments, agent_command, ask
from src.ui.sandbox.forge_settings import Connection, native_path
from src.ui.sandbox.frames import BODY, END, HEAD, read_frame
from src.ui.sandbox.launch import _sandbox_environment, launch, project_of
from src.ui.sandbox.model_relay import ModelRelay
from src.ui.sandbox.place import Place, folder_name, parse
from src.ui.sandbox.transcript_copy import TranscriptCopy
from src.ui.sandbox.version import CLAUDE_CODE
from ui_fakes import ui_request

PLACE = Place("projects", "/workspace")
FORGE = {"name": "projects", "host": "myserver.local", "port": 29410, "user": "projects", "folder": "/workspace", "alias": ""}
LAB = {"name": "lab", "host": "lab.local", "port": 22, "user": "me", "folder": "/home/me/code", "alias": ""}
UI = {"x-bridge-ui": "1"}


def test_sandbox_folders_are_read_and_others_refused():
    assert parse("forge://projects") == PLACE
    assert parse("forge://projects/workspace/app/").uri == "forge://projects/workspace/app"
    assert [folder_name(uri) for uri in ("forge://projects/workspace", "forge://projects/workspace/app")] == ["projects", "app"]
    for bad in ("forge://projects/etc", "forge://projects/workspace/../etc", "forge://-oProxy/workspace", "forge:///workspace"):
        with pytest.raises(ValueError):
            parse(bad)


def test_the_same_claude_code_is_installed_in_a_sandbox_and_in_the_image():
    dockerfile = (Path(__file__).parents[1] / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"claude-code@([\d.]+)", dockerfile).group(1) == CLAUDE_CODE


def test_the_ssh_command_uses_only_the_bridge_key(monkeypatch):
    monkeypatch.setattr(connection.shutil, "which", lambda name: name)
    with pytest.raises(BridgeError):
        _ssh_arguments(PLACE)
    forge_settings.add(**FORGE)
    arguments = _ssh_arguments(PLACE)
    assert arguments[-5:] == ["-p", "29410", "-l", "projects", "myserver.local"]
    forge_settings.add(**LAB)
    assert _ssh_arguments(Place("lab", "/workspace"))[-5:] == ["-p", "22", "-l", "me", "lab.local"]
    assert "IdentitiesOnly=yes" in arguments and "none" in arguments
    assert "UserKnownHostsFile=forge_known_hosts" in arguments and not any('"' in each for each in arguments)
    assert forge_settings.key_path().read_bytes().startswith(b"-----BEGIN OPENSSH PRIVATE KEY-----\n")
    assert '"' not in agent_command()


def test_sandboxes_of_the_persons_ssh_config_work_without_setup(tmp_path, bridge_home, monkeypatch):
    monkeypatch.setattr(connection.shutil, "which", lambda name: name)
    (bridge_home / "ssh-config").write_text(
        "Host *\n  User everyone\nHost forge-projects\n  HostName server\n  Port 29410\n  User projects\n"
        "Host web\n  User deploy\nhost=lab\n  port = 29410\n  user = \"lab\"\nHost forge-bad\n  User -oProxyCommand=x\n")
    shown = ui_request(tmp_path, "GET", "/web/api/sandboxes").json()
    assert [(each["name"], each["detected"]) for each in shown["connections"]] == [("projects", True), ("lab", True)]
    assert shown["hosts"] == ["forge-projects", "web", "lab", "forge-bad"]
    arguments = _ssh_arguments(PLACE)
    assert arguments[-1] == "forge-projects" and "ForwardAgent=no" in arguments and "-i" not in arguments
    assert "forge-projects" in _failure(_entry("projects"), "Permission denied (publickey).").message
    forge_settings.add(**FORGE)
    assert _ssh_arguments(PLACE)[-1] == "myserver.local"
    forge_settings.add(name="web", folder="/srv/web", alias="web")
    assert _ssh_arguments(Place("web", "/workspace"))[-1] == "web"


def test_settings_refuse_values_that_ssh_would_read_as_options():
    for bad in ({"host": "-oProxyCommand=x"}, {"host": "a b"}, {"name": "-x"}, {"user": "-x"}, {"user": "a b"}, {"port": "22"},
                {"alias": "-oProxyCommand=x"}, {"folder": "code"}, {"folder": "/"}, {"folder": "/home/../etc"}, {"folder": "//x"}):
        with pytest.raises(ValueError):
            forge_settings.add(**{**LAB, **bad})
    assert forge_settings.load() == []


def test_connections_saved_by_older_versions_still_work(bridge_home):
    (bridge_home / "forge.json").write_text(json.dumps({"host": "myserver.local", "port": 29410, "sandboxes": ["projects", "-x"]}))
    assert forge_settings.load() == [Connection(**FORGE)]
    forge_settings.add(**LAB)
    assert [entry.name for entry in forge_settings.load()] == ["projects", "lab"]


def test_the_folder_of_a_connection_stands_behind_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    forge_settings.add(**LAB)
    assert native_path("forge://lab/workspace/app") == "/home/me/code/app" and native_path(PLACE.uri) == "/workspace"
    copy = TranscriptCopy(Place("lab", "/workspace"), forge_settings.root_of("lab"))
    for name, folder in (("c1", "/home/me/code/app"), ("c2", "/etc")):
        row = json.dumps({"type": "user", "cwd": folder, "message": {"content": "hello"}}).encode() + b"\n"
        copy.add({"id": name, "start": 0, "end": len(row)}, row)
    heads = [read_head(next((tmp_path / "projects").glob(f"*/{name}.jsonl")))[0] for name in ("c1", "c2")]
    assert heads == ["forge://lab/workspace/app", "forge://lab/workspace"]


def test_only_the_identity_of_that_server_is_forgotten():
    path = forge_settings.known_hosts_path()
    path.write_text("[myserver.local]:29410 ssh-ed25519 A\nmyserver.local ssh-ed25519 B\nlab.local,10.0.0.2 ssh-ed25519 C\n")
    forge_settings.forget_identity(Connection(**FORGE))
    forge_settings.forget_identity(Connection(**LAB))
    assert path.read_text() == "myserver.local ssh-ed25519 B\n"


def test_the_page_lists_adds_and_removes_sandboxes(tmp_path):
    added = ui_request(tmp_path, "POST", "/web/api/sandboxes", json=FORGE, headers=UI).json()["connections"]
    assert added == [{**FORGE, "forge": True, "detected": False}]
    assert ui_request(tmp_path, "POST", "/web/api/sandboxes", json=FORGE, headers=UI).status_code == 400
    moved = {**{key: value for key, value in FORGE.items() if key != "name"}, "host": "other.local"}
    changed = ui_request(tmp_path, "PUT", "/web/api/sandboxes/projects", json=moved, headers=UI).json()["connections"]
    assert [(each["name"], each["host"]) for each in changed] == [("projects", "other.local")]
    assert ui_request(tmp_path, "DELETE", "/web/api/sandboxes/projects/identity", headers=UI).status_code == 204
    shown = ui_request(tmp_path, "GET", "/web/api/sandboxes").json()
    assert shown["key"].startswith("ssh-ed25519 ") and "PRIVATE" not in json.dumps(shown)
    assert ui_request(tmp_path, "DELETE", "/web/api/sandboxes/projects", headers=UI).json()["connections"] == []
    assert ui_request(tmp_path, "POST", "/web/api/sandboxes/projects/setup", headers=UI).status_code == 404


def test_refused_connections_say_what_to_do():
    assert "add ClaudeBridge's key" in _failure(Connection(**FORGE), "projects@x: Permission denied (publickey).").message
    assert "does not answer" in _failure(Connection(**FORGE), "ssh: connect to host x port 29410: Connection refused").message
    assert "authorized_keys of me" in _failure(Connection(**LAB), "me@x: Permission denied (publickey).").message
    assert "Forget server identity" in _failure(Connection(**LAB), "Host key verification failed.").message
    assert "ssh said: bad option" in _failure(Connection(**LAB), "first\r\nbad option\r\n").message


def test_the_reason_is_read_when_ssh_writes_it_in_pieces():
    async def run():
        errors = asyncio.StreamReader()
        errors.feed_data(b"\r\n")
        asyncio.get_running_loop().call_later(0.01, errors.feed_data, b"Connection refused")
        asyncio.get_running_loop().call_later(0.02, errors.feed_eof)
        return await _said(errors)

    assert "refused" in asyncio.run(run())


def test_no_key_goes_into_a_sandbox():
    kept, base = _sandbox_environment({"ANTHROPIC_BASE_URL": "http://127.0.0.1:29654/freemodels", "ANTHROPIC_AUTH_TOKEN": "local",
                                       "CLAUDE_CODE_MAX_CONTEXT_TOKENS": "1", "OPENAI_API_KEY": "x", "PATH": "x"})
    assert base.endswith("/freemodels") and kept == {"CLAUDE_CODE_MAX_CONTEXT_TOKENS": "1"}
    for env in ({"ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic", "ANTHROPIC_AUTH_TOKEN": "key"},
                {"ANTHROPIC_API_KEY": "key"}, {"ANTHROPIC_BASE_URL": "http://127.0.0.1:296541"}):
        with pytest.raises(BridgeError):
            _sandbox_environment(env)


def test_the_relay_reaches_only_the_model_addresses_with_its_token():
    seen = []

    async def run():
        sent = asyncio.StreamReader()

        async def send(data):
            sent.feed_data(data)

        def answer(request):
            seen.append((str(request.url), request.headers["authorization"], "cookie" in request.headers))
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"data: hi\n\n")

        relay = ModelRelay("http://127.0.0.1:29654/freemodels", send, httpx.AsyncClient(transport=httpx.MockTransport(answer)))
        good = {"Authorization": f"Bearer {relay.token}", "Cookie": "x"}
        statuses = []
        for path, headers in (("/v1/messages?beta=true", good), ("/web/api/sessions", good), ("/v1/messages", {}),
                              ("http://127.0.0.1:1/v1/messages", good), ("/v1/messages/../../quota", good)):
            relay.request(1, json.dumps({"path": path, "headers": headers}).encode() + b"\n{}")
            kind, _, head = await read_frame(sent)
            assert kind == HEAD
            statuses.append(json.loads(head)["status"])
            while (await read_frame(sent))[0] != END:
                pass
            await asyncio.sleep(0)
        await relay.close()
        return statuses

    assert asyncio.run(run()) == [200, 403, 403, 403, 403]
    assert seen == [("http://127.0.0.1:29654/freemodels/v1/messages?beta=true", "Bearer local", False)]


def test_a_copied_conversation_keeps_its_place_and_cannot_touch_others(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    own = tmp_path / "projects" / "D--Work" / "mine.jsonl"
    own.parent.mkdir(parents=True)
    own.write_text("{}\n")
    copy = TranscriptCopy(PLACE)
    row = json.dumps({"type": "user", "cwd": "/workspace/app", "message": {"content": "hello there"}}).encode() + b"\n"
    copy.add({"id": "c1", "start": 0, "end": len(row)}, row)
    copy.add({"id": "c1", "start": len(row), "end": 2 * len(row)}, row)
    copy.add({"id": "mine", "start": 0, "end": 3}, b"{}\n")
    copy.add({"id": "../x", "start": 0, "end": 3}, b"{}\n")
    path = next((tmp_path / "projects").glob("*/c1.jsonl"))
    assert read_head(path) == ("forge://projects/workspace/app", "hello there") and len(path.read_bytes().splitlines()) == 2
    assert copy.known("c1") == {"id": "c1", "offset": 2 * len(row)} and copy.known("mine") == {}
    assert own.read_text() == "{}\n" and len(list(tmp_path.rglob("*.jsonl"))) == 2


FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, sys, urllib.request
from pathlib import Path
folder = Path.home() / ".claude/projects/-workspace"
folder.mkdir(parents=True, exist_ok=True)
for line in sys.stdin:
    print(json.dumps({"type": "system", "subtype": "init", "session_id": "s1", "cwd": os.getcwd()}, separators=(",", ":")), flush=True)
    ask = urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages", data=b"{}",
                                 headers={"Authorization": "Bearer " + os.environ["ANTHROPIC_AUTH_TOKEN"]})
    answer = urllib.request.urlopen(ask).read().decode()
    with (folder / "s1.jsonl").open("a") as file:
        file.write(json.dumps({"type": "user", "uuid": "u1", "cwd": os.getcwd(), "message": {"content": "hi"}}) + "\n")
    print(json.dumps({"result": answer, "args": sys.argv[1:], "pad": "x" * 300, "session_id": "s1", "type": "result"}, separators=(",", ":")), flush=True)
'''


@pytest.mark.skipif(os.name == "nt", reason="agent.py runs on Linux only")
def test_a_whole_turn_in_a_sandbox(tmp_path, monkeypatch):
    home, work = tmp_path / "home", tmp_path / "work"
    program = home / ".claude-bridge/claude/node_modules/.bin/claude"
    program.parent.mkdir(parents=True)
    (work / "app").mkdir(parents=True)
    (work / "a.txt").write_text("text")
    (tmp_path / "secret").write_text("no")
    program.write_text(FAKE_CLAUDE)
    program.chmod(0o755)
    package = home / ".claude-bridge/claude/node_modules/@anthropic-ai/claude-code/package.json"
    package.parent.mkdir(parents=True)
    npm = tmp_path / "bin/npm"
    npm.parent.mkdir()
    npm.write_text(f"#!/bin/sh\necho '{{\"version\": \"1.0.0\"}}' > {package}\necho run >> {tmp_path}/installs\n")
    npm.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "bridge-claude"))

    async def shell(place, command):
        pipe = asyncio.subprocess.PIPE
        return await asyncio.create_subprocess_exec("/bin/sh", "-c", command, stdin=pipe, stdout=pipe, stderr=pipe,
                                                    env={**os.environ, "HOME": str(home), "PATH": f"{npm.parent}:{os.environ['PATH']}",
                                                         "FORGE_WORKSPACE": str(work)})

    monkeypatch.setattr(connection, "transport", shell)

    async def model(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: 5\r\nconnection: close\r\n\r\nmodel")
        await writer.drain()
        writer.close()

    async def run():
        server = await asyncio.start_server(model, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setenv("BRIDGE_PORT", str(port))
        assert (await project_of(PLACE.uri))["git_root"] is None
        await project_of(PLACE.uri)
        assert (tmp_path / "installs").read_text() == "run\n"  # installed by the first use only
        assert (await ask(PLACE, "folders"))[0] == {"path": "/workspace", "parent": None, "folders": ["app"]}
        assert await ask(PLACE, "read", name="a.txt") == ({"name": "a.txt"}, b"text")
        assert (await ask(PLACE, "read", name="../secret"))[0] == {"name": None}
        (work / "app/b.txt").write_text("b")
        forge_settings.add(**{**LAB, "folder": str((work / "app").resolve())})
        assert await ask(Place("lab", "/workspace"), "read", name="b.txt") == ({"name": "b.txt"}, b"b")
        (tmp_path / "link").symlink_to(work)
        forge_settings.change(**{**LAB, "folder": str(tmp_path.resolve() / "link")})
        with pytest.raises(BridgeError, match="is a link"):
            await ask(Place("lab", "/workspace"), "look")
        with pytest.raises(BridgeError, match="does not exist"):
            await project_of("forge://projects/workspace/none")
        process = await launch(["claude", "--model", "opus"], {"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}"}, PLACE.uri)
        process.stdin.write(b"{}\n")
        await process.stdin.drain()
        lines = [json.loads(await asyncio.wait_for(process.stdout.readline(), 15)) for _ in range(2)]
        saved = await asyncio.to_thread(saved_history, "s1")  # there before the result is
        process.kill()
        await asyncio.wait_for(process.wait(), 10)
        server.close()
        return lines, saved

    lines, saved = asyncio.run(run())
    assert lines[1]["result"] == "model" and lines[1]["args"] == ["--model", "opus"]
    assert len(saved) == 1 and saved[0]["cwd"].startswith("forge://projects/")
