"""Exercise the Windows launcher and Claude Code with loopback-only APIs."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

from src.tiers import load_tiers
from tools.bridge_under_test import BridgeUnderTest, prepare
from tools.claude_runner import ClaudeRunner
from tools.fake_router import BASE, FAKE_KEY, OWN_TOKEN, FakeRouter
from tools.router_scripts import converse, pick, powershell, setup

STREAM = ("--output-format", "stream-json", "--verbose")


class RouterCheck:
    """The checks in the order they run: each goes on from what the ones before it saved."""

    def __init__(self, sandbox: Path, fake: FakeRouter, bridge: BridgeUnderTest) -> None:
        self.sandbox = sandbox
        self.fake = fake
        self.bridge = bridge
        self.saved = sandbox / ".claude-bridge" / "routers.json"
        self.original = ""
        self.free_id = self.omni_id = ""
        self.project = Path()
        self.runner = ClaudeRunner(sandbox, bridge)
        self.runner.env.update(USERPROFILE=str(sandbox), CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                               CLAUDE_CODE_MAX_RETRIES="0", NO_PROXY="127.0.0.1,localhost")
        fake.read_path = self.runner.folder / "fixture.txt"
        fake.read_path.write_text("READ FIXTURE", encoding="utf-8")

    async def run(self) -> None:
        for check in (self.not_set_up, self.setup_saves, self.changed_url, self.slow_catalog, self.refused_key, self.freellmapi_session, self.omniroute_session, self.fork, self.resume_elsewhere, self.switch, self.minimax, self.anthropic, self.openai):
            await check()

    async def not_set_up(self) -> None:
        result = await self.runner.run("--freellmapi", "-p", "NO REQUEST")
        assert result.code and "not set up" in result.output
        assert not self.fake.paths

    async def setup_saves(self) -> None:
        free = await setup(self.runner, ["7", f"{BASE}/free/v1/", "", "?", "sonnet", "1", "", "", ""])
        assert "vendor/sonnet-family" in free and "settings saved" in free, free
        await setup(self.runner, ["6", f"{BASE}/omni", "", "", "", "", ""])
        self.original = self.saved.read_text(encoding="utf-8")
        assert FAKE_KEY not in self.original
        assert json.loads(self.original)["freellmapi"]["window"] == 96000
        assert self.fake.paths == ["/free/v1/models?available=true", "/omni/v1/models"], self.fake.paths
        print("Setup filters models, clamps context, and keeps DPAPI-encrypted keys.")

    async def changed_url(self) -> None:
        moved = await setup(self.runner, ["6", f"{BASE}/elsewhere"], key="")
        assert "URL changed" in moved and "No key for this URL" in moved, moved
        assert self.saved.read_text(encoding="utf-8") == self.original and len(self.fake.paths) == 2, self.fake.paths
        kept = await setup(self.runner, ["6", "", "", "", "", "", ""], key="")
        assert "Enter = keep saved key" in kept and "settings saved" in kept, kept
        self.original = self.saved.read_text(encoding="utf-8")
        print("A changed URL never gets the saved key; the same URL keeps it.")

    async def slow_catalog(self) -> None:
        catalog = f". ./tools/routers.ps1; $key = ConvertTo-SecureString '{FAKE_KEY}' -AsPlainText -Force; "
        slow = await powershell(self.runner, catalog + f"(Get-RouterCatalog '{BASE}/slow' $key).models.Count; "
                                                  f"(Get-RouterCatalog '{BASE}/slow' $key -Seconds 1).error")
        assert slow.split()[0] == "2" and "no answer within 1 seconds" in slow, slow
        print("A slow model list is waited for; a timeout says so.")

    async def refused_key(self) -> None:
        self.saved.write_text(self.original.replace(f"{BASE}/free", f"{BASE}/denied"), encoding="utf-8")
        refused = await self.runner.run("--freellmapi", "-p", "NO REQUEST")
        assert "key refused. Continuing on Codex." in refused.output and not self.fake.requests, refused.describe()
        self.saved.write_text(self.original, encoding="utf-8")

    async def freellmapi_session(self) -> None:
        self.runner.env["ANTHROPIC_API_KEY"] = "inherited-fixture"
        free_run = await self.runner.run("--freellmapi", "-p", "CHECK-READ", *STREAM,
                                    "--allowedTools", "Read", "TaskCreate", "TaskUpdate")
        assert not free_run.code, free_run.describe()
        del self.runner.env["ANTHROPIC_API_KEY"]
        free_init = next(entry for entry in free_run.events() if entry.get("subtype") == "init")
        self.free_id = free_init["session_id"]
        assert free_init["permissionMode"] == "default", free_init["permissionMode"]
        assert any(block.get("type") == "tool_result" and "READ FIXTURE" in json.dumps(block)
                   for block in free_run.blocks("tool_result")), free_run.describe()
        succeeded = {block.get("tool_use_id") for block in free_run.blocks("tool_result") if not block.get("is_error")}
        assert {"toolu_create", "toolu_update"} <= succeeded, free_run.describe()
        requests = [body for provider, body in self.fake.requests if provider == "free" and len(body.get("tools", [])) > 1]
        assert requests[0]["model"] == "vendor/sonnet-family" and requests[0]["stream"], free_run.describe()
        print(f"Streaming, Read, and quiet-view task round trips. CLI max_tokens={requests[0].get('max_tokens')}.")
        tools = {tool.get("name") for tool in requests[0]["tools"]}
        print(f"Advertised tools: WebSearch={'WebSearch' in tools}; "
              f"quiet-view tasks={sorted(tools & {'TodoWrite', 'TaskCreate', 'TaskUpdate', 'TaskList'})}.")

    async def omniroute_session(self) -> None:
        self.runner.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "64000"
        omni_run = await self.runner.run("--omniroute", "-p", "NEW OMNI", *STREAM, "--permission-mode=plan")
        del self.runner.env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"]
        assert not omni_run.code, omni_run.describe()
        omni_init = next(entry for entry in omni_run.events() if entry.get("subtype") == "init")
        self.omni_id = omni_init["session_id"]
        assert omni_init["permissionMode"] == "plan"
        assert any(provider == "omni" and request["max_tokens"] == 64000 for provider, request in self.fake.requests)
        print("OmniRoute fixture received max_tokens=64000.")
        self.project = next((Path(self.runner.env["CLAUDE_CONFIG_DIR"]) / "projects").glob("*/" + self.omni_id + ".jsonl")).parent
        for session_id, name in ((self.free_id, "FreeLLMAPI"), (self.omni_id, "OmniRoute")):
            origin = self.project / session_id / "ccb-providers" / "origin"
            assert origin.is_file() and origin.read_text(encoding="utf-8") == name, str(origin)
        assert await pick(self.runner, self.project, "-Latest") == self.omni_id  # any provider of the bridge counts
        resumed = await self.runner.run("--omniroute", "-p", "RESUME OMNI", "--resume", self.omni_id, *STREAM)
        assert not resumed.code, resumed.describe()
        assert [body["model"] for provider, body in self.fake.requests if provider == "omni" and
                len(body.get("tools", [])) > 1][-1] == "auto/coding"
        assert "continues on OmniRoute" not in resumed.output, resumed.describe()

    async def fork(self) -> None:
        fork = await self.runner.run("-p", "FORK ON CODEX", "--resume", self.omni_id, "--fork-session", *STREAM)
        assert not fork.code, fork.describe()
        fork_id = next(entry for entry in fork.events() if entry.get("subtype") == "init")["session_id"]
        fork_origin = self.project / fork_id / "ccb-providers" / "origin"
        assert fork_id != self.omni_id and not fork_origin.exists()
        assert await pick(self.runner, self.project, "-Latest") == fork_id
        assert fork_origin.read_text(encoding="utf-8") == "OmniRoute"
        print("A fork keeps the origin of its parent.")

    async def resume_elsewhere(self) -> None:
        codex = await self.runner.run("-p", "RESUME ON CODEX", "--resume", self.free_id, *STREAM)
        assert not codex.code and "came from FreeLLMAPI. It continues on Codex." in codex.output, codex.describe()
        assert codex.main, codex.describe()
        assert not any(item.get("type") == "reasoning" for item in codex.main[0].payload["input"])
        self.runner.env.update(ANTHROPIC_BASE_URL=f"{BASE}/claude", ANTHROPIC_AUTH_TOKEN=OWN_TOKEN)
        plain = await self.runner.run("--plain", "-p", "RESUME ON CLAUDE", "--resume", self.omni_id,
                                 "--model", "claude-haiku-5-5", *STREAM)
        assert not plain.code and "came from OmniRoute. It continues on Claude." in plain.output, plain.describe()
        claude_request = next(body for provider, body in self.fake.requests if provider == "claude" and
                              len(body.get("tools", [])) > 1)
        retained = any(block.get("type") == "thinking" for message in claude_request["messages"]
                       if isinstance(message["content"], list) for block in message["content"])
        print(f"Resumed on fake-backed Codex and Claude. Claude request kept unsigned thinking: {retained}.")

    async def switch(self) -> None:
        """One Claude session goes to OmniRoute, to Codex and back."""
        self.runner.env.update(ANTHROPIC_BASE_URL=f"{BASE}/claude", ANTHROPIC_AUTH_TOKEN=OWN_TOKEN)
        self.fake.requests.clear()
        self.fake.credentials.clear()
        before = len(self.bridge.requests)
        results = await converse(self.runner, ["FIRST", "/provider omniroute", "SECOND", "/provider codex", "THIRD",
                                          "/provider claude", "FOURTH"], "--plain", "--model", "sonnet")
        said = [str(result.get("result")) for result in results]
        assert "goes to OmniRoute" in said[1] and "goes to Codex" in said[3] and "goes to Claude" in said[5], said
        assert not any(result.get("is_error") for result in results), said
        main = [(provider, body) for provider, body in self.fake.requests if len(body.get("tools", [])) > 1]
        assert [provider for provider, _ in main] == ["claude", "omni", "claude"], said
        assert main[1][1]["model"] == "auto/coding", main[1][1]["model"]
        assert main[0][1]["model"].startswith("claude-sonnet") and main[2][1]["model"] == main[0][1]["model"]
        codex = [request for request in self.bridge.requests[before:] if request.is_main]
        assert len(codex) == 1 and codex[0].body["model"] == load_tiers()["sonnet"], [r.body["model"] for r in codex]
        efforts = [body.get("output_config", {}).get("effort") for _, body in main]
        assert efforts + [codex[0].payload["reasoning"].get("effort")] == ["medium"] * 4, efforts
        wanted = {"claude": f"Bearer {OWN_TOKEN}", "omni": f"Bearer {FAKE_KEY}"}
        assert all(sent == wanted[provider] for provider, sent in self.fake.credentials), "a key went to the wrong server"
        print("A running session moves between Claude, OmniRoute and Codex on medium effort; no key crosses over.")
        assert all(path != "/quota" for path in self.fake.paths), self.fake.paths
        print("Router checks used loopback only.")

    async def minimax(self) -> None:
        # An API provider of providers.json: no model list, HTTPS or localhost only, and its own key.
        listed = len(self.fake.paths)
        try:
            await setup(self.runner, ["2", "http://example.com/anthropic"])
            raise RuntimeError("plain HTTP was accepted for an API provider")
        except AssertionError as error:
            assert "Provider setup failed" in str(error), error
        assert "minimax" not in json.loads(self.saved.read_text(encoding="utf-8"))
        added = await setup(self.runner, ["2", f"{BASE}/omni", "", "", "", "", ""])
        assert "MiniMax API settings saved" in added and len(self.fake.paths) == listed, added
        assert json.loads(self.saved.read_text(encoding="utf-8"))["minimax"]["window"] == 1000000
        sent = len(self.fake.requests)
        api_run = await self.runner.run("--minimax", "-p", "REPLY ONLY", "--output-format", "stream-json", "--verbose")
        assert not api_run.code, api_run.describe()
        assert any(body["model"] == "MiniMax-M4" for _, body in self.fake.requests[sent:]), api_run.describe()
        assert all(token == f"Bearer {FAKE_KEY}" for _, token in self.fake.credentials[sent:]), "the saved key was not sent"
        switched = await powershell(self.runner, "& ./tools/switch-provider.ps1 -Provider minimax")
        assert json.loads(switched)["variables"]["CLAUDE_CODE_BRIDGE_ROUTER"] == "MiniMax API"
        assert json.loads(switched)["variables"]["ANTHROPIC_AUTH_TOKEN"] == FAKE_KEY
        print("An API provider is set up without a model list, runs with its own key and can be switched to.")

    async def anthropic(self) -> None:
        # Anthropic API: the key is Claude Code's own ANTHROPIC_API_KEY, the models keep Claude's names.
        added = await setup(self.runner, ["5", f"{BASE}/anthropic"])
        assert "Anthropic API settings saved" in added, added
        sent = len(self.fake.requests)
        run = await self.runner.run("--anthropic", "-p", "REPLY ONLY", "--output-format", "stream-json", "--verbose")
        assert not run.code, run.describe()
        assert any(provider == "anthropic" and body["model"].startswith("claude-sonnet")
                   for provider, body in self.fake.requests[sent:]), run.describe()
        assert all(token == FAKE_KEY for _, token in self.fake.credentials[sent:]), "a bearer token went with the key"
        switched = json.loads(await powershell(self.runner, "& ./tools/switch-provider.ps1 -Provider anthropic"))["variables"]
        assert switched["ANTHROPIC_API_KEY"] == FAKE_KEY and switched["ANTHROPIC_AUTH_TOKEN"] is None
        assert switched["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "claude-sonnet-5-5" and switched["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] is None
        print("The Anthropic API runs with its key as ANTHROPIC_API_KEY and Claude's own models.")

    async def openai(self) -> None:
        # OpenAI API: the bridge holds the key and reads what PowerShell saved; Claude Code gets "local".
        added = await setup(self.runner, ["4", f"{BASE}/openai", "", "", "", "", ""])
        assert "OpenAI API settings saved" in added, added
        before = os.environ.get("BRIDGE_AUTH_DIR")
        os.environ["BRIDGE_AUTH_DIR"] = str(self.sandbox / ".claude-bridge")  # the test bridge runs in this process
        try:
            run = await self.runner.run("--openai", "-p", "REPLY ONLY", "--output-format", "stream-json", "--verbose")
        finally:
            if before is None:
                del os.environ["BRIDGE_AUTH_DIR"]
            else:
                os.environ["BRIDGE_AUTH_DIR"] = before
        assert not run.code and "/openai/v1/messages" in self.bridge.paths, run.describe()
        assert run.main[0].payload["model"] == "gpt-6.1-sol", run.describe()
        switched = await powershell(self.runner, "& ./tools/switch-provider.ps1 -Provider openai")
        assert FAKE_KEY not in switched
        variables = json.loads(switched)["variables"]
        assert variables["ANTHROPIC_BASE_URL"].endswith("/openai") and variables["ANTHROPIC_AUTH_TOKEN"] == "local"
        print("The OpenAI API runs through the bridge; its key never reaches Claude Code.")


async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ccb-routers-") as directory:
        sandbox = Path(directory)
        prepare(sandbox)
        async with FakeRouter() as fake, BridgeUnderTest(sandbox / "auth") as bridge:
            await RouterCheck(sandbox, fake, bridge).run()


if __name__ == "__main__":
    # Keep the test inside the Windows check budget even if the CLI stops responding.
    if os.name != "nt":
        raise SystemExit("This check requires Windows PowerShell and DPAPI.")
    asyncio.run(asyncio.wait_for(main(), 170))
