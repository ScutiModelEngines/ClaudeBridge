# ClaudeBridge features

Everything here is built and working.

## Bridge

- [x] Local server on `127.0.0.1:29654` that speaks the Anthropic Messages API
- [x] Forwards requests to the Codex backend with your own ChatGPT login (separate from the Codex CLI login)
- [x] Streaming and non-streaming answers, tool calls, images and PDFs
- [x] Reasoning kept between turns, short reasoning summary as a thinking block
- [x] Web search through the Codex web search
- [x] Claude Code effort level passed to Codex
- [x] Used-up plan limit reported at once, with its reset time
- [x] Token refresh with one retry on 401
- [x] Local-only guard: loopback bind, foreign `Origin` and `Host` refused
- [x] Logs status, model, token counts and plan use only, never tokens or bodies
- [x] `GET /health` (tells whether the running bridge is stale) and `GET /quota` (plan limits)

## Providers

- [x] Codex, Claude, FreeLLMAPI and OmniRoute choices in `run.bat`
- [x] Router setup with DPAPI-encrypted keys, catalog search and context window
- [x] Switch provider in a running session and keep the conversation
- [x] Per-tier model choice (`setup.bat` option 3), full Claude model ids mapped to their tier

## Sessions

- [x] One Windows Terminal window, a tab for the bridge and a tab per session
- [x] New, continue and pick-from-list conversations, filtered by starting provider
- [x] Delete a conversation from the list (Recycle Bin)
- [x] `/bridge` opens another session
- [x] Default project folder
- [x] Medium effort at session start

## Claude Code mods

- [x] Prompt band with provider, model, effort and usage
- [x] Provider row, tier and effort controls, `auto` model pick per prompt
- [x] Context and plan limit readings (WARN from 70%, CRIT from 90%)
- [x] Quiet view: task list instead of tool calls
- [x] Push to the current branch instead of refusing on `main`
- [x] No commit credit line for GPT models
- [x] Auto mode checks made by the session's GPT model

## Setup and releases

- [x] `setup.bat` menu: login, models, folder, quiet view, routers, update
- [x] Dependency check for uv, Claude Code and Codex CLI, with a winget install offer
- [x] Update from the latest GitHub release (`run.bat` U, `setup.bat` option 7)
- [x] CI: tests on every push and pull request
- [x] Release workflow: tag `vX.Y.Z` publishes `ClaudeBridge-X.Y.Z.zip`
- [x] `tools.update_check` verifies a new Claude Code version against a fake backend (no quota)
- [x] `tools.probe` live check of the backend
