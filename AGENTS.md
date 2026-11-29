# ClaudeCodexBridge

Local server on `127.0.0.1:29654` that speaks the Anthropic Messages API and calls the Codex backend with a ChatGPT login, so the Claude Code CLI can run on GPT models. Native Windows, no Docker, no UI, no database.

## Agent instructions

Edit `AGENTS.md`; `CLAUDE.md` only imports it through `@AGENTS.md`.

## Commands

Set `UV_CACHE_DIR=D:/User/.uv-cache` and `UV_LINK_MODE=copy` before every uv command.

- Install: `uv sync`
- Test: `uv run pytest -q`
- Windows launcher, router and bridge-restart checks (no quota, ports 29901–29903): `powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1`
- Session: `run.bat`. One Windows Terminal window `claude-codex` with a tab per run. Choices are Codex (default), Claude (`--plain`), FreeLLMAPI (`--freellmapi`) and OmniRoute (`--omniroute`). Only Codex starts the bridge at launch. All choices start on medium effort.
- Router setup: `setup.bat routers` or option 6. Per-router URL, DPAPI key, tier IDs and context window live in `%USERPROFILE%\.claude-codex-bridge\routers.json`. The default URLs send keys over plain HTTP on the LAN. FreeLLMAPI warns that pooling free accounts may violate provider terms.
- Router Windows check (no quota, ports 29901 and 29903): `powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1 routers`
- Bridge only: `setup.bat start`; log in: `setup.bat login`; change the tier models: `setup.bat models`; change the default project folder (`.defaultfolder`, not tracked): `setup.bat folder`; switch quiet view (off while `.fullview` exists, not tracked): `setup.bat view`
- `bridge-quiet-settings.json` is `bridge-settings.json` plus the keys of `quiet-settings.json`: change them together
- Tier model defaults live in `models.default.json`; the user's choice in `models.json` (not tracked). `tools/models.ps1` and `src/tiers.py` both read them. The user chose this over a database and web UI.
- Claude Code mods, loaded by `claude-codex.ps1` on all four choices: `provider-picker` owns the prompt band and `push-current-branch` adjusts the push instruction. Run `claude plugin validate mods/<name>` and `claude plugin test mods/<name>`.
- `/bridge` (`mods/provider-picker/hooks/bridge.ts`, `tools/new-session.ps1`) opens another `run.bat` tab. The script drops every `ANTHROPIC*` and `CLAUDE*` variable of the session before it starts.
- The band uses `bodyColumns` and the host's scrolling. Keep it above Ponytail by reordering whole rows in `AbovePromptList`. Preserve other plugins' trees and yield the band during surveys and on other surfaces.
- After a Claude Code update (no quota, port 29901): `uv run python -m tools.update_check`
- Live check (costs plan quota, ask first): `uv run python -m tools.probe <model>`
- The variables of a provider live in `tools/provider-env.ps1`. A new one also goes into `point()` in `mods/provider-picker/hooks/provider.ts`, which must keep setting the address to nowhere first and the real one last. The switch script prints the router key to the mod's pipe only.
- Keep router traffic direct from Claude Code. Routers default to permission mode `default`. Only the local Codex bridge serves `/quota`. Preserve the `SessionStart` and `session.append` conversation records in `mods/provider-picker/hooks/model.ts`.

## Rules

- Never read, print or log `auth.json`, tokens, headers or request bodies. Failures log status and a shortened message only (`log_failure`). Answers log model, token counts and plan use (`log_success`). The only response headers that leave `src/upstream.py` are the plan limit numbers parsed by `src/quota.py`, for the log line (`quota_note`) and `GET /quota`; never header text.
- The server binds `127.0.0.1` only, and refuses `Origin` headers and foreign `Host` headers. Keep both.
- Identify as `claude-codex-bridge`. Do not copy the official client's identity without asking the user.
- `src/request_map.py` and `src/stream_map.py` stay pure (no I/O). All I/O is async.
- Tests use `httpx.MockTransport`; no network.
- Design and protocol facts: `docs/plan.md`.
