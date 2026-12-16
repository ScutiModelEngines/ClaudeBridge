# ClaudeBridge

Local server on `127.0.0.1:29654` that speaks the Anthropic Messages API and calls the Codex backend with a ChatGPT login, so the Claude Code CLI can run on GPT models. Native Windows, no Docker, no database. A local web UI at `/ui` runs Claude Code sessions in the browser (`src/ui`, `web/`).

## Agent instructions

Edit `AGENTS.md`; `CLAUDE.md` only imports it through `@AGENTS.md`.

## Commands

Set `UV_CACHE_DIR=D:/.uv-cache` and `UV_LINK_MODE=copy` before every uv command.

- Install: `uv sync`
- Test: `uv run pytest -q`
- Windows launcher, router and bridge-restart checks (no quota, ports 29901–29903): `powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1`
- Terminal sessions: `cli.bat`. Web UI: `web.vbs` (no console window; it runs `web.bat` hidden) or `web.bat` (opens `web/loading.html` at once, starts the bridge hidden; the page polls `/health` and moves to `/ui/`). Update: `update.bat`. Menu: `setup.bat`. One Windows Terminal window `claude-bridge` with a tab per run. Choices are Codex (default), Claude (`--plain`), FreeLLMAPI (`--freellmapi`), OmniRoute (`--omniroute`) and each API provider (`--<id>`). Only Codex and the OpenAI API start the bridge at launch. All choices start on medium effort.
- Router setup: `setup.bat routers` or option 6. Per-router URL, DPAPI key, tier IDs and context window live in `%USERPROFILE%\.claude-bridge\routers.json`. The default URLs send keys over plain HTTP on the LAN. FreeLLMAPI warns that pooling free accounts may violate provider terms.
- Router Windows check (no quota, ports 29901 and 29903): `powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1 routers`
- Bridge only: `setup.bat start`; log in: `setup.bat login`; change the tier models: `setup.bat models`; change the default project folder (`.defaultfolder`, not tracked): `setup.bat folder`; switch quiet view (off while `.fullview` exists, not tracked): `setup.bat view`
- `bridge-quiet-settings.json` is `bridge-settings.json` plus the keys of `quiet-settings.json`: change them together
- Tier model defaults live in `models.default.json`; the user's choice in `models.json` (not tracked). `tools/models.ps1` and `src/tiers.py` both read them. The user chose this over a database and web UI.
- API-key providers: `providers.json`, read by `tools/providers.ps1` and `src/providers.py`. All keep their key in `routers.json`; `auth` says where it goes: `token` to Claude Code as a bearer token, `api_key` to Claude Code as `ANTHROPIC_API_KEY` (Anthropic), `bridge` to the bridge only (OpenAI, served at `/openai/v1/messages` by `src/openai_api.py`; a GPT id alone never marks a conversation as OpenAI, only its origin record). A new one also needs its line in `cli.bat` and in the provider-picker mod.
- Claude Code mods, loaded by `claude-bridge.ps1` on all four choices: `provider-picker` owns the prompt band and `push-current-branch` adjusts the push instruction. Run `claude plugin validate mods/<name>` and `claude plugin test mods/<name>`.
- `session-guard` blocks a fourth identical tool call that keeps returning the same result, and splits an argument a router garbled. Web sessions load this mod only (`src/ui/runner.py`), and the runner writes their `ccb-providers` answer records itself.
- `/bridge` (`mods/provider-picker/hooks/bridge.ts`, `tools/new-session.ps1`) opens another `cli.bat` tab. The script drops every `ANTHROPIC*` and `CLAUDE*` variable of the session before it starts.
- The band uses `bodyColumns` and the host's scrolling. Keep it above Ponytail by reordering whole rows in `AbovePromptList`. Preserve other plugins' trees and yield the band during surveys and on other surfaces.
- Web UI: `http://127.0.0.1:29654/ui/` (`?fake=1` plays demo data, no server calls). `src/ui/runner.py` runs one headless `claude -p --input-format stream-json` process per session with `--permission-prompt-tool stdio`, hooks on (off only for the route and probe calls; `AGENT_HOST=Bridge` names bridge sessions to them, as in `cli.bat`), and maps its output to browser events (`src/ui/events.py`, pure). `src/ui/api.py` serves `/ui/api` and SSE; mutating calls need `X-Bridge-UI: 1`; `LocalOnly` accepts an `Origin` only for `/ui` and only when it equals the request's own `http://<Host>`. UI settings and the session index are JSON files in `~/.claude-bridge/ui/`. Never log message text or tool input. Providers: Codex, Claude, FreeLLMAPI, OmniRoute and the API providers. The Connections page (`src/ui/connections.py`, `web/connections.js`) sets them up; its router defaults mirror `tools/routers.ps1`.
- MCP servers: stdio servers in `src/mcp_servers/`, listed in `catalog.py` (`SERVERS`; a new server is one module and one entry, and shows on the web UI's `#mcp` page). Switches are `~/.claude-bridge/mcp.json`; `runner.py` and `claude-bridge.ps1` add `catalog.claude_args(provider)` to new sessions. `search.py` must write nothing to stdout but the protocol, and runs in other MCP clients too, so it reads no Claude Code variable.
- Releases: bump `version` in `pyproject.toml`, push, then push a tag `vX.Y.Z` that matches it. `.github/workflows/release.yml` runs the tests and publishes a release with `ClaudeBridge-X.Y.Z.zip` (tracked files, `git archive`). `ci.yml` runs the Python tests, the markdown test and a syntax check of every `web/*.js` and `.mjs` file on every push and pull request.
- Interactive `setup.bat` (`:deps`) first checks for uv, Claude Code and Codex CLI, and offers a winget install of the missing ones. `setup.bat start` never asks.
- Update, three ways: `update.bat`, `setup.bat` (option 7 or `setup.bat update`) and the update button of the web UI. The first two run `tools/update.ps1`; the web UI asks it with `-Check` and applies it through `tools/apply-update.ps1`, a detached script that waits for the bridge to end, updates, then starts the bridge hidden again and leaves its result in `.update.log`. It compares `version` with the latest release; a git checkout fast-forwards to the tag, a zip install copies the release zip over the folder. The batch files end in `exit` inside a block, because the update replaces them while they run. `-Check` only reports (exit 2 = newer release).
- After a Claude Code update (no quota, port 29901): `uv run python -m tools.update_check`
- Live check (costs plan quota, ask first): `uv run python -m tools.probe <model>`
- The variables of a provider live in `tools/provider-env.ps1`. A new one also goes into `point()` in `mods/provider-picker/hooks/provider.ts`, which must keep setting the address to nowhere first and the real one last. The switch script prints the router key to the mod's pipe only.
- Keep router traffic direct from Claude Code. Routers default to permission mode `default`. Only the local Codex bridge serves `/quota`. Preserve the `SessionStart` and `session.append` conversation records in `mods/provider-picker/hooks/model.ts`.

## Rules

- Never read, print or log `auth.json`, tokens, headers or request bodies. Failures log status and a shortened message only (`log_failure`). Answers log model, token counts and plan use (`log_success`). The only response headers that leave `src/upstream.py` are the plan limit numbers parsed by `src/quota.py`, for the log line (`quota_note`) and `GET /quota`; never header text.
- The server binds `127.0.0.1` only, and refuses `Origin` headers and foreign `Host` headers. Keep both.
- Identify as `claude-bridge`. Do not copy the official client's identity without asking the user.
- `src/request_map.py` and `src/stream_map.py` stay pure (no I/O). All I/O is async.
- Tests use `httpx.MockTransport`; no network.
- Protocol facts: `docs/protocol.md`. Finished features: `docs/features.md`. Do not commit plans or unbuilt designs to this public repo.
- Exception to the workspace "page content uses the whole space" ruling: the web UI chat column (thread, composer, footer line, search bar, jump button) is capped at 880px and centred, like Claude Code, through `--side` in `web/style.css`. The user asked for it.
- No flicker in the web UI. The app is invisible (`html.hydrating`, set in `web/index.html`) until `chat.js` has done its first real render, so no placeholder label, wrong screen or default position is ever painted; keep any new first-paint content behind that guard. A popover menu stays invisible until `positionMenu` has placed it (`data-placed`, `.menu:popover-open:not([data-placed])` in `web/style.css`); a new menu that positions itself must do the same. `tests/test_ui.py::test_web_ui_has_its_flicker_guards` checks both.
- Shared session policy: change `src/ui/session_policy.py` for both frontends, not separate terminal/web policies. `tools/session_control.py` and `mods/session-guard/hooks/native.ts` are native adapters; `src/ui/runner.py` adapts headless events. The terminal command `/bridge-session` uses the same workflow controller in `src/ui/api.py` as the browser. Conversation metadata uses a shared `ccb-session.json` sidecar; do not run the same native conversation concurrently in both frontends.
- The web UI and the `cli.bat` sessions stay in step: a fix or feature in one goes into the other too, unless it only makes sense there (tabs and the welcome screen are UI only; the prompt band and `/bridge` are CLI only). Where both read the same files (conversation titles and `ccb-providers` origin records, tier lists, the default folder, `pick-folder.ps1`), they apply the same rules. When you change one side, say what you did about the other.
