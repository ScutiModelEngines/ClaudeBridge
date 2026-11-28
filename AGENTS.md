# ClaudeCodexBridge

Local server on `127.0.0.1:29654` that speaks the Anthropic Messages API and calls the Codex backend with a ChatGPT login, so the Claude Code CLI can run on GPT models. Native Windows, no Docker, no UI, no database.

## Agent instructions

Edit `AGENTS.md`; `CLAUDE.md` only imports it through `@AGENTS.md`.

## Commands

Set `UV_CACHE_DIR=D:/User/.uv-cache` and `UV_LINK_MODE=copy` before every uv command.

- Install: `uv sync`
- Test: `uv run pytest -q`
- Windows checks of `run.bat`, `setup.bat` and the bridge restart (no quota, ports 29901 and 29902): `powershell -NoProfile -ExecutionPolicy Bypass -File tests\windows\check.ps1`
- Session: `run.bat`. One Windows Terminal window `claude-codex`: a bridge tab and one tab per run. It asks Codex (default) or Claude; Claude runs `claude-codex.ps1 --plain`, without the bridge
- Bridge only: `setup.bat start`; log in: `setup.bat login`; change the tier models: `setup.bat models`; change the default project folder (`.defaultfolder`, not tracked): `setup.bat folder`; switch quiet view (off while `.fullview` exists, not tracked): `setup.bat view`
- `bridge-quiet-settings.json` is `bridge-settings.json` plus the keys of `quiet-settings.json`: change them together
- Tier model defaults live in `models.default.json`; the user's choice in `models.json` (not tracked). `tools/models.ps1` and `src/tiers.py` both read them. The user chose this over a database and web UI.
- Claude Code mods, loaded by `claude-codex.ps1` only (every folder in `mods/`): `tier-picker`, `context-bar`, `push-current-branch`; test: `claude plugin test mods/<name>`; check: `claude plugin validate mods/<name>`
- After a Claude Code update (no quota, port 29901): `uv run python -m tools.update_check`
- Live check (costs plan quota, ask first): `uv run python -m tools.probe <model>`

## Rules

- Never read, print or log `auth.json`, tokens, headers or request bodies. Failures log status and a shortened message only (`log_failure`). Answers log model, token counts and plan use (`log_success`). The only response headers that leave `src/upstream.py` are the plan limit numbers parsed by `src/quota.py`, for the log line (`quota_note`) and `GET /quota`; never header text.
- The server binds `127.0.0.1` only, and refuses `Origin` headers and foreign `Host` headers. Keep both.
- Identify as `claude-codex-bridge`. Do not copy the official client's identity without asking the user.
- `src/request_map.py` and `src/stream_map.py` stay pure (no I/O). All I/O is async.
- Tests use `httpx.MockTransport`; no network.
- Design and protocol facts: `docs/plan.md`.
