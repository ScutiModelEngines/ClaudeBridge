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
- [x] Web UI retry rewinds the conversation to that request and sends it again
- [x] Web UI messages typed during a turn: Enter sends into the turn, Ctrl+Enter queues for after it
- [x] Local-only guard: loopback bind, foreign `Origin` and `Host` refused
- [x] Logs status, model, token counts and plan use only, never tokens or bodies
- [x] `GET /health` (tells whether the running bridge is stale) and `GET /quota` (plan limits)

## Providers

- [x] Codex, Claude, FreeLLMAPI and OmniRoute choices in `cli.bat`
- [x] API-key providers from `providers.json` (MiniMax API, DeepSeek API, OpenAI API, Anthropic API), in `cli.bat`, a running session and the web UI
- [x] OpenAI API through the bridge, so the key never enters Claude Code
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

## MCP servers

- [x] `web_search` over OmniRoute and FreeLLMAPI `/v1/search`, with fallback, in router sessions
- [x] `rerank`, `decide`, `embed_texts`, `speak`, `transcribe`, `generate_image` and `generate_video` over the same routers, off until switched on
- [x] Generated images, audio and video shown in the web UI chat
- [x] MCP servers page in the web UI with a saved on/off switch per server, used by the web UI and `cli.bat`

## Claude Code mods

- [x] Prompt band with provider, model, effort and usage
- [x] Provider row, tier and effort controls, `auto` model pick per prompt
- [x] Context and plan limit readings (WARN from 70%, CRIT from 90%)
- [x] Quiet view: task list instead of tool calls
- [x] Push to the current branch instead of refusing on `main`
- [x] No commit credit line for GPT models
- [x] Auto mode checks made by the session's GPT model
- [x] `session-guard`: a fourth identical tool call with the same result is refused, and a garbled router argument is split

## Setup and releases

- [x] `setup.bat` menu: login, models, folder, quiet view, routers, update
- [x] Dependency check for uv, Claude Code and Codex CLI, with a winget install offer
- [x] Update from the latest GitHub release (`update.bat`, `setup.bat` option 7, the update button of the web UI)
- [x] CI: tests on every push and pull request
- [x] Release workflow: tag `vX.Y.Z` publishes `ClaudeBridge-X.Y.Z.zip`
- [x] `tools.update_check` verifies a new Claude Code version against a fake backend (no quota)
- [x] `tools.probe` live check of the backend

## Web UI (`/ui`)

- [x] Browser sessions: one headless Claude Code process each, streamed over SSE with resume from the last event
- [x] Chat with markdown, tool cards, diff cards, todo list, notices and a status band
- [x] Permission cards: allow, allow always, deny
- [x] Right panel with Environment and the Context breakdown (`/context`)
- [x] Providers Codex, Claude, FreeLLMAPI and OmniRoute; Codex sessions use the real context window
- [x] Connections page (`#providers`): Codex sign-in and tier models, router and API-key setup with model suggestions, and a connection test per provider
- [x] Cost is shown for Claude sessions only; the bridge keeps a rotating log in `~/.claude-bridge/log/bridge.log`
- [x] Settings dialog, rename and close session; sessions reload as stopped and resume on the next message
- [x] Same-origin only: loopback `Host`, same-origin `Origin`, `X-Bridge-UI` header on changes
- [x] `web.bat` and `setup.bat` (option 8) open the page
- [x] A router that does not answer at launch gives way to Codex, then Claude (`cli.bat` and the web UI resume); `/health` reports `login`
- [x] `cli.bat` folder prompt: B opens the Windows folder dialog
- [x] Switch provider in a running session (like `/bridge` in the terminal); a provider that cannot be reached is an error
- [x] Auto model: the Light tier picks the tier of each prompt, never Extreme (like the terminal band)
- [x] Saved terminal conversations: continue one with the folder, provider, tier and permission mode it used; delete one to the Recycle Bin (`tools/recycle.ps1`, shared with `cli.bat`); a notice when the provider changed
- [x] `web.vbs` runs `web.bat` with no console window at all
- [x] `web.bat` opens a loading page at once (`web/loading.html`) while it starts the bridge in the background (no terminal); a Stop bridge button in the web UI ends it and all sessions
- [x] Web UI: Restart bridge button; after a stop, a Start bridge button (`claudebridge://` link, registered at stop)
- [x] Update from the web UI: check, confirm, the bridge restarts on the new version and the page reloads (`tools/apply-update.ps1`)
- [x] Tabs: `Alt+Right` and `Alt+Left` open the next and the previous tab; the first request of a new conversation names the tab
- [x] A tab dot shows only a permission (amber), a question (periwinkle) or a finished run not yet seen (green); the list of sessions is polled every 3 s for the tabs that are not open
- [x] While a run goes on, one live line at the end of the conversation shows what runs now ("Running sleep 50s", else "Working") with its time; its chevron opens the task list
- [x] A Tasks block at the end of the conversation shows the task list (Claude Code's `TaskCreate` and `TaskUpdate`, as in the quiet view of `cli.bat`); web sessions turn the task tools on (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1`) and ask the model to keep the list
- [x] Each request shows when it was sent. Each answer shows its reply time and model ("Replied in 4m 26s · 9:45 AM · provider · model"). Background work stays visible after a reply, and checklist items advance through task tools.
- [x] The message box grows with its text, up to about 38% of the window height
- [x] The message box paints `/commands`, `@paths`, `code`, **bold**, *italic* and fenced code blocks while you type; three backticks at the start of a line add the closing fence
- [x] Attach files: pictures (png, jpeg, gif, webp, 5 MB) and text files (200 KB), up to 5, as tiles above the box (button, paste or drag); pictures go to Claude as image data, text files are written into the message
- [x] Buttons under a request (send again, edit, copy, fork) and under the last reply of a turn (copy, fork, pin, read aloud); fork copies the whole conversation with `--fork-session`
- [x] A finished turn folds its thinking and tool calls into one closed line that names them ("Ran 2 commands, edited a file"); a running turn shows them as they happen; a session restored after a bridge restart replays its saved conversation, as does resuming one
- [x] Several waiting approvals or questions page as "1 of 3"; the tab dot, a desktop notification (else a beep and the tab title) tell of an approval, a question or a finished run
- [x] The saved conversations list is newest first by the last request or response, with Ctrl, Shift and Ctrl+Shift selection as in Explorer and one background delete to the Recycle Bin; sessions on a router get a `ccb-providers/origin` record so they show in the list
- [x] The welcome card switches off like a CRT while a session opens, the bridge icon of `web/loading.html` morphs into the first screen, and the page stays hidden until its first render (no flicker)
