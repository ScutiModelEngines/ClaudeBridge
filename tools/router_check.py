"""Exercise the Windows launcher and Claude Code with loopback-only APIs."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from src.tiers import load_tiers
from tools.update_check import ROOT, BridgeUnderTest, ClaudeRunner, prepare

PORT = 29903
BASE = f"http://127.0.0.1:{PORT}"
FAKE_KEY = "fake-router-key"
OWN_TOKEN = "own-claude-token"  # the Claude choice's own, never a router's


class FakeRouter:
    """Echo a Claude id on OmniRoute, independent of the requested model."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict]] = []
        self.paths: list[str] = []
        self.credentials: list[tuple[str, str]] = []  # where each model request went and what it carried
        app = Starlette(routes=[
            Route("/{provider}/v1/models", self.models),
            Route("/{provider}/v1/messages/count_tokens", self.count, methods=["POST"]),
            Route("/{provider}/v1/messages", self.answer, methods=["POST"]),
        ])
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="critical"))

    async def __aenter__(self) -> FakeRouter:
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            if self.task.done():
                await self.task
                raise RuntimeError(f"Could not bind port {PORT}")
            await asyncio.sleep(0.05)
        return self

    async def __aexit__(self, *error) -> None:
        self.server.should_exit = True
        await self.task

    async def models(self, request) -> JSONResponse:
        self.paths.append(str(request.url.path) + ("?" + request.url.query if request.url.query else ""))
        if request.path_params["provider"] == "slow":
            await asyncio.sleep(5)  # longer than a first version waited
        provider = request.path_params["provider"]
        sent = (request.headers.get("x-api-key") if provider == "anthropic"
                else request.headers.get("authorization", "").removeprefix("Bearer "))
        if provider == "denied" or sent != FAKE_KEY:
            return JSONResponse({}, 401)
        return JSONResponse({"data": [{"id": "vendor/sonnet-family", "context_length": 96000},
                                      {"id": "vendor/other"}]})

    async def count(self, request) -> JSONResponse:
        self.paths.append(request.url.path)
        if request.headers.get("authorization") != f"Bearer {FAKE_KEY}":
            return JSONResponse({}, 401)
        return JSONResponse({"input_tokens": 50})

    async def answer(self, request) -> JSONResponse | StreamingResponse:
        provider = request.path_params["provider"]
        key = OWN_TOKEN if provider == "claude" else FAKE_KEY
        self.credentials.append((provider, " ".join(filter(None, (request.headers.get("authorization"),
                                                                    request.headers.get("x-api-key"))))))
        wanted = (None, FAKE_KEY) if provider == "anthropic" else (f"Bearer {key}", None)
        if (request.headers.get("authorization"), request.headers.get("x-api-key")) != wanted:
            return JSONResponse({"type": "error", "error": {"type": "authentication_error", "message": "refused"}}, 401)
        body = await request.json()
        self.requests.append((provider, body))
        tool_names = {tool.get("name") for tool in body.get("tools", [])}
        history = json.dumps(body["messages"])
        tool = None
        if "CHECK-READ" in history:
            fixture_tools = [
                ("toolu_read", "Read", {"file_path": str(self.read_path)}),
                ("toolu_create", "TaskCreate", {"subject": "Check fixture", "description": "Check local fixture"}),
                ("toolu_update", "TaskUpdate", {"taskId": "1", "status": "completed"}),
            ]
            tool = next(((id_, name, args) for id_, name, args in fixture_tools
                         if name in tool_names and id_ not in history), None)
        blocks = []
        if provider in ("free", "omni") and len(tool_names) > 1:
            blocks.append({"type": "thinking", "thinking": "Fixture reasoning", "signature": ""})
        if tool:
            id_, name, args = tool
            blocks.append({"type": "tool_use", "id": id_, "name": name, "input": args})
        else:
            blocks.append({"type": "text", "text": "ROUTER DONE"})
        model = "claude-sonnet-5-5" if provider == "omni" else body["model"]
        reason = "tool_use" if tool else "end_turn"
        message = {"id": f"msg_{len(self.requests)}", "type": "message", "role": "assistant", "model": model,
                   "content": blocks, "stop_reason": reason, "stop_sequence": None,
                   "usage": {"input_tokens": 50, "output_tokens": 12}}
        if not body.get("stream"):
            return JSONResponse(message)

        async def chunks():
            yield event("message_start", message={**message, "content": [], "stop_reason": None})
            for index, block in enumerate(blocks):
                key = {"thinking": "thinking", "text": "text", "tool_use": "input"}[block["type"]]
                start = {**block, key: {} if key == "input" else ""}
                yield event("content_block_start", index=index, content_block=start)
                delta = ({"type": "input_json_delta", "partial_json": json.dumps(block[key])} if key == "input"
                         else {"type": f"{key}_delta", key: block[key]})
                yield event("content_block_delta", index=index, delta=delta)
                if key == "thinking":
                    yield event("content_block_delta", index=index, delta={"type": "signature_delta", "signature": ""})
                yield event("content_block_stop", index=index)
            yield event("message_delta", delta={"stop_reason": reason, "stop_sequence": None},
                        usage={"output_tokens": 12})
            yield event("message_stop")

        return StreamingResponse(chunks(), media_type="text/event-stream")


def event(kind: str, **fields) -> str:
    return f"event: {kind}\ndata: {json.dumps(dict(type=kind, **fields))}\n\n"


async def powershell(runner: ClaudeRunner, script: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-Command", script, cwd=ROOT, env=runner.env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    output, errors = await asyncio.wait_for(process.communicate(), 15)
    assert process.returncode == 0 and not errors, output.decode(errors="replace") + errors.decode(errors="replace")
    return output.decode(errors="replace")


async def setup(runner: ClaudeRunner, answers: list[str], key: str = FAKE_KEY) -> str:
    """Feed deterministic setup inputs without invoking Read-Host on redirected stdin."""
    lines = ", ".join("'" + answer + "'" for answer in answers)
    secret = f"ConvertTo-SecureString '{key}' -AsPlainText -Force" if key else "New-Object Security.SecureString"
    script = f"""
    $global:routerFixtureAnswers = New-Object 'Collections.Generic.Queue[string]'
    @({lines}) | ForEach-Object {{ $global:routerFixtureAnswers.Enqueue($_) }}
    function Read-Host($Prompt, [switch]$AsSecureString) {{
        if ($AsSecureString) {{ Write-Host $Prompt; return {secret} }}
        $global:routerFixtureAnswers.Dequeue()
    }}
    & './tools/routers.ps1' -Edit
    exit $LASTEXITCODE
"""
    return await powershell(runner, script)


async def pick(runner: ClaudeRunner, project: Path, *arguments: str) -> str:
    process = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-File", str(ROOT / "tools" / "pick-conversation.ps1"),
        "-Folder", str(project), *arguments, env=runner.env,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    output, errors = await asyncio.wait_for(process.communicate(), 10)
    assert process.returncode == 0 and not errors, errors.decode(errors="replace")
    return output.decode(errors="replace").strip()


async def converse(runner: ClaudeRunner, lines: list[str], *arguments: str) -> list[dict]:
    """One running session that gets the lines one by one, as a person types them. Returns each line's result."""
    process = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-File", str(ROOT / "claude-bridge.ps1"), *arguments, "-p",
        "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", cwd=runner.folder,
        env=runner.env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2 ** 24)
    results = []
    try:
        for line in lines:
            message = {"type": "user", "message": {"role": "user", "content": line}}
            process.stdin.write(f"{json.dumps(message)}{chr(10)}".encode())
            await process.stdin.drain()
            # A switch answers twice: for "/provider" and for the "/model" it runs afterwards.
            left = 2 if line.startswith("/provider ") else 1
            while left:
                answer = await asyncio.wait_for(process.stdout.readline(), 40)
                assert answer, f"The session ended at {line!r}: {results}"
                if answer.startswith(b"{") and json.loads(answer).get("type") == "result":
                    if left == 2 or not line.startswith("/provider "):
                        results.append(json.loads(answer))
                    left -= 1
        process.stdin.close()
        await asyncio.wait_for(process.wait(), 20)
    finally:
        if process.returncode is None:
            killer = await asyncio.create_subprocess_exec(
                "taskkill", "/t", "/f", "/pid", str(process.pid), stdout=asyncio.subprocess.DEVNULL)
            await killer.wait()
    return results


async def check_switch(runner: ClaudeRunner, fake: FakeRouter, bridge: BridgeUnderTest) -> None:
    """One Claude session goes to OmniRoute, to Codex and back."""
    runner.env.update(ANTHROPIC_BASE_URL=f"{BASE}/claude", ANTHROPIC_AUTH_TOKEN=OWN_TOKEN)
    fake.requests.clear()
    fake.credentials.clear()
    before = len(bridge.requests)
    results = await converse(runner, ["FIRST", "/provider omniroute", "SECOND", "/provider codex", "THIRD",
                                      "/provider claude", "FOURTH"], "--plain", "--model", "sonnet")
    said = [str(result.get("result")) for result in results]
    assert "goes to OmniRoute" in said[1] and "goes to Codex" in said[3] and "goes to Claude" in said[5], said
    assert not any(result.get("is_error") for result in results), said
    main = [(provider, body) for provider, body in fake.requests if len(body.get("tools", [])) > 1]
    assert [provider for provider, _ in main] == ["claude", "omni", "claude"], said
    assert main[1][1]["model"] == "auto/coding", main[1][1]["model"]
    assert main[0][1]["model"].startswith("claude-sonnet") and main[2][1]["model"] == main[0][1]["model"]
    codex = [request for request in bridge.requests[before:] if request.is_main]
    assert len(codex) == 1 and codex[0].body["model"] == load_tiers()["sonnet"], [r.body["model"] for r in codex]
    efforts = [body.get("output_config", {}).get("effort") for _, body in main]
    assert efforts + [codex[0].payload["reasoning"].get("effort")] == ["medium"] * 4, efforts
    wanted = {"claude": f"Bearer {OWN_TOKEN}", "omni": f"Bearer {FAKE_KEY}"}
    assert all(sent == wanted[provider] for provider, sent in fake.credentials), "a key went to the wrong server"
    print("A running session moves between Claude, OmniRoute and Codex on medium effort; no key crosses over.")


async def check(sandbox: Path, fake: FakeRouter, bridge: BridgeUnderTest) -> None:
    runner = ClaudeRunner(sandbox, bridge)
    runner.env.update(USERPROFILE=str(sandbox), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                      CLAUDE_CODE_MAX_RETRIES="0", NO_PROXY="127.0.0.1,localhost")
    fake.read_path = runner.folder / "fixture.txt"
    fake.read_path.write_text("READ FIXTURE", encoding="utf-8")
    result = await runner.run("--freellmapi", "-p", "NO REQUEST")
    assert result.code and "not set up" in result.output
    assert not fake.paths

    free = await setup(runner, ["1", f"{BASE}/free/v1/", "", "?", "sonnet", "1", "", "", ""])
    assert "vendor/sonnet-family" in free and "settings saved" in free, free
    await setup(runner, ["2", f"{BASE}/omni", "", "", "", "", ""])
    saved = sandbox / ".claude-bridge" / "routers.json"
    original = saved.read_text(encoding="utf-8")
    assert FAKE_KEY not in original
    assert json.loads(original)["freellmapi"]["window"] == 96000
    assert fake.paths == ["/free/v1/models?available=true", "/omni/v1/models"], fake.paths
    print("Setup filters models, clamps context, and keeps DPAPI-encrypted keys.")

    moved = await setup(runner, ["2", f"{BASE}/elsewhere"], key="")
    assert "URL changed" in moved and "No key for this URL" in moved, moved
    assert saved.read_text(encoding="utf-8") == original and len(fake.paths) == 2, fake.paths
    kept = await setup(runner, ["2", "", "", "", "", "", ""], key="")
    assert "Enter = keep saved key" in kept and "settings saved" in kept, kept
    original = saved.read_text(encoding="utf-8")
    print("A changed URL never gets the saved key; the same URL keeps it.")

    catalog = f". ./tools/routers.ps1; $key = ConvertTo-SecureString '{FAKE_KEY}' -AsPlainText -Force; "
    slow = await powershell(runner, catalog + f"(Get-RouterCatalog '{BASE}/slow' $key).models.Count; "
                                              f"(Get-RouterCatalog '{BASE}/slow' $key -Seconds 1).error")
    assert slow.split()[0] == "2" and "no answer within 1 seconds" in slow, slow
    print("A slow model list is waited for; a timeout says so.")

    stream = ("--output-format", "stream-json", "--verbose")
    saved.write_text(original.replace(f"{BASE}/free", f"{BASE}/denied"), encoding="utf-8")
    refused = await runner.run("--freellmapi", "-p", "NO REQUEST")
    assert "key refused. Continuing on Codex." in refused.output and not fake.requests, refused.describe()
    saved.write_text(original, encoding="utf-8")
    runner.env["ANTHROPIC_API_KEY"] = "inherited-fixture"
    free_run = await runner.run("--freellmapi", "-p", "CHECK-READ", *stream,
                                "--allowedTools", "Read", "TaskCreate", "TaskUpdate")
    assert not free_run.code, free_run.describe()
    del runner.env["ANTHROPIC_API_KEY"]
    free_init = next(entry for entry in free_run.events() if entry.get("subtype") == "init")
    free_id = free_init["session_id"]
    assert free_init["permissionMode"] == "default", free_init["permissionMode"]
    assert any(block.get("type") == "tool_result" and "READ FIXTURE" in json.dumps(block)
               for block in free_run.blocks("tool_result")), free_run.describe()
    succeeded = {block.get("tool_use_id") for block in free_run.blocks("tool_result") if not block.get("is_error")}
    assert {"toolu_create", "toolu_update"} <= succeeded, free_run.describe()
    requests = [body for provider, body in fake.requests if provider == "free" and len(body.get("tools", [])) > 1]
    assert requests[0]["model"] == "vendor/sonnet-family" and requests[0]["stream"], free_run.describe()
    print(f"Streaming, Read, and quiet-view task round trips. CLI max_tokens={requests[0].get('max_tokens')}.")
    tools = {tool.get("name") for tool in requests[0]["tools"]}
    print(f"Advertised tools: WebSearch={'WebSearch' in tools}; "
          f"quiet-view tasks={sorted(tools & {'TodoWrite', 'TaskCreate', 'TaskUpdate', 'TaskList'})}.")

    runner.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "64000"
    omni_run = await runner.run("--omniroute", "-p", "NEW OMNI", *stream, "--permission-mode=plan")
    del runner.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"]
    assert not omni_run.code, omni_run.describe()
    omni_init = next(entry for entry in omni_run.events() if entry.get("subtype") == "init")
    omni_id = omni_init["session_id"]
    assert omni_init["permissionMode"] == "plan"
    assert any(provider == "omni" and request["max_tokens"] == 64000 for provider, request in fake.requests)
    print("OmniRoute fixture received max_tokens=64000.")
    project = next((Path(runner.env["CLAUDE_CONFIG_DIR"]) / "projects").glob("*/" + omni_id + ".jsonl")).parent
    for session_id, name in ((free_id, "FreeLLMAPI"), (omni_id, "OmniRoute")):
        origin = project / session_id / "ccb-providers" / "origin"
        assert origin.is_file() and origin.read_text(encoding="utf-8") == name, str(origin)
    assert await pick(runner, project, "-Latest") == omni_id  # any provider of the bridge counts
    resumed = await runner.run("--omniroute", "-p", "RESUME OMNI", "--resume", omni_id, *stream)
    assert not resumed.code, resumed.describe()
    assert [body["model"] for provider, body in fake.requests if provider == "omni" and
            len(body.get("tools", [])) > 1][-1] == "auto/coding"
    assert "continues on OmniRoute" not in resumed.output, resumed.describe()

    fork = await runner.run("-p", "FORK ON CODEX", "--resume", omni_id, "--fork-session", *stream)
    assert not fork.code, fork.describe()
    fork_id = next(entry for entry in fork.events() if entry.get("subtype") == "init")["session_id"]
    fork_origin = project / fork_id / "ccb-providers" / "origin"
    assert fork_id != omni_id and not fork_origin.exists()
    assert await pick(runner, project, "-Latest") == fork_id
    assert fork_origin.read_text(encoding="utf-8") == "OmniRoute"
    print("A fork keeps the origin of its parent.")

    codex = await runner.run("-p", "RESUME ON CODEX", "--resume", free_id, *stream)
    assert not codex.code and "came from FreeLLMAPI. It continues on Codex." in codex.output, codex.describe()
    assert codex.main, codex.describe()
    assert not any(item.get("type") == "reasoning" for item in codex.main[0].payload["input"])
    runner.env.update(ANTHROPIC_BASE_URL=f"{BASE}/claude", ANTHROPIC_AUTH_TOKEN=OWN_TOKEN)
    plain = await runner.run("--plain", "-p", "RESUME ON CLAUDE", "--resume", omni_id,
                             "--model", "claude-haiku-5-5", *stream)
    assert not plain.code and "came from OmniRoute. It continues on Claude." in plain.output, plain.describe()
    claude_request = next(body for provider, body in fake.requests if provider == "claude" and
                          len(body.get("tools", [])) > 1)
    retained = any(block.get("type") == "thinking" for message in claude_request["messages"]
                   if isinstance(message["content"], list) for block in message["content"])
    print(f"Resumed on fake-backed Codex and Claude. Claude request kept unsigned thinking: {retained}.")

    await check_switch(runner, fake, bridge)
    assert all(path != "/quota" for path in fake.paths), fake.paths
    print("Router checks used loopback only.")

    # An API provider of providers.json: no model list, HTTPS or localhost only, and its own key.
    listed = len(fake.paths)
    try:
        await setup(runner, ["3", "http://example.com/anthropic"])
        raise RuntimeError("plain HTTP was accepted for an API provider")
    except AssertionError as error:
        assert "Provider setup failed" in str(error), error
    assert "minimax" not in json.loads(saved.read_text(encoding="utf-8"))
    added = await setup(runner, ["3", f"{BASE}/omni", "", "", "", "", ""])
    assert "MiniMax API settings saved" in added and len(fake.paths) == listed, added
    assert json.loads(saved.read_text(encoding="utf-8"))["minimax"]["window"] == 1000000
    sent = len(fake.requests)
    api_run = await runner.run("--minimax", "-p", "REPLY ONLY", "--output-format", "stream-json", "--verbose")
    assert not api_run.code, api_run.describe()
    assert any(body["model"] == "MiniMax-M4" for _, body in fake.requests[sent:]), api_run.describe()
    assert all(token == f"Bearer {FAKE_KEY}" for _, token in fake.credentials[sent:]), "the saved key was not sent"
    switched = await powershell(runner, "& ./tools/switch-provider.ps1 -Provider minimax")
    assert json.loads(switched)["variables"]["CLAUDE_CODE_BRIDGE_ROUTER"] == "MiniMax API"
    assert json.loads(switched)["variables"]["ANTHROPIC_AUTH_TOKEN"] == FAKE_KEY
    print("An API provider is set up without a model list, runs with its own key and can be switched to.")

    # Anthropic API: the key is Claude Code's own ANTHROPIC_API_KEY, the models keep Claude's names.
    added = await setup(runner, ["6", f"{BASE}/anthropic"])
    assert "Anthropic API settings saved" in added, added
    sent = len(fake.requests)
    run = await runner.run("--anthropic", "-p", "REPLY ONLY", "--output-format", "stream-json", "--verbose")
    assert not run.code, run.describe()
    assert any(provider == "anthropic" and body["model"].startswith("claude-sonnet")
               for provider, body in fake.requests[sent:]), run.describe()
    assert all(token == FAKE_KEY for _, token in fake.credentials[sent:]), "a bearer token went with the key"
    switched = json.loads(await powershell(runner, "& ./tools/switch-provider.ps1 -Provider anthropic"))["variables"]
    assert switched["ANTHROPIC_API_KEY"] == FAKE_KEY and switched["ANTHROPIC_AUTH_TOKEN"] is None
    assert switched["ANTHROPIC_DEFAULT_SONNET_MODEL"] is None and switched["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] is None
    print("The Anthropic API runs with its key as ANTHROPIC_API_KEY and Claude's own models.")

    # OpenAI API: the bridge holds the key and reads what PowerShell saved; Claude Code gets "local".
    added = await setup(runner, ["5", f"{BASE}/openai", "", "", "", "", ""])
    assert "OpenAI API settings saved" in added, added
    before = os.environ.get("BRIDGE_AUTH_DIR")
    os.environ["BRIDGE_AUTH_DIR"] = str(sandbox / ".claude-bridge")  # the test bridge runs in this process
    try:
        run = await runner.run("--openai", "-p", "REPLY ONLY", "--output-format", "stream-json", "--verbose")
    finally:
        if before is None:
            del os.environ["BRIDGE_AUTH_DIR"]
        else:
            os.environ["BRIDGE_AUTH_DIR"] = before
    assert not run.code and "/openai/v1/messages" in bridge.paths, run.describe()
    assert run.main[0].payload["model"] == "gpt-6.1-sol", run.describe()
    switched = await powershell(runner, "& ./tools/switch-provider.ps1 -Provider openai")
    assert FAKE_KEY not in switched
    variables = json.loads(switched)["variables"]
    assert variables["ANTHROPIC_BASE_URL"].endswith("/openai") and variables["ANTHROPIC_AUTH_TOKEN"] == "local"
    print("The OpenAI API runs through the bridge; its key never reaches Claude Code.")


async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ccb-routers-") as directory:
        sandbox = Path(directory)
        prepare(sandbox)
        async with FakeRouter() as fake, BridgeUnderTest(sandbox / "auth") as bridge:
            await check(sandbox, fake, bridge)


if __name__ == "__main__":
    # Keep the test inside the Windows check budget even if the CLI stops responding.
    if os.name != "nt":
        raise SystemExit("This check requires Windows PowerShell and DPAPI.")
    asyncio.run(asyncio.wait_for(main(), 170))
