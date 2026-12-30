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
- [x] Web UI retry rewinds the conversation to before that request, removes it from the chat log and puts its text back in the message box to edit and send again; edit lets you change a request in place and resend it, overwriting the earlier version; both wait until the current run is stopped
- [x] Web UI messages typed during a turn: Enter sends into the turn, Ctrl+Enter queues for after it; the arrow on a message that still says "Sending" stops the current step so Claude reads it now; edit and remove take a waiting message back until Claude has read it
- [x] `count_tokens` route with a local estimate, and PDF documents given by URL downloaded and sent as files
- [x] Short retry (up to 3 attempts) for transient 5xx and 429 responses on Codex before the stream starts
- [x] Local-only guard: loopback bind, foreign `Origin` and `Host` refused
- [x] Server version in Docker with a password, reached from other devices ([server.md](server.md)); sign out, or change the password to sign out every other device
- [x] Logs status, model, token counts and plan use only, never tokens or bodies
- [x] `GET /health` (tells whether the running bridge is stale) and `GET /quota` (plan limits)

## Providers

- [x] FreeRouter, Codex, Claude and API key choices in `cli.bat`
- [x] API-key providers from `providers.json` (MiniMax API, DeepSeek API, OpenAI API, Anthropic API, OpenRouter API), in `cli.bat`, a running session and the web UI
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

- [x] Check an enabled built-in or HTTP/SSE server on demand. The check initializes MCP and lists tools without invoking them. URL checks use the first account without advancing rotation. Custom commands and external launchers remain unverified.

- [x] `web_search` over FreeRouter `/v1/search` in FreeRouter sessions
- [x] `rerank`, `decide`, `embed_texts`, `speak`, `transcribe`, `generate_image` and `generate_video` over the same routers, off until switched on
- [x] Generated images, audio and video shown in the web UI chat
- [x] MCP servers modal in the web UI with a saved on/off switch per server, used by the web UI and `cli.bat`
- [x] Your own MCP servers (command, HTTP or SSE) with encrypted variables and headers, and a Roblox Studio preset, for every provider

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

## Web UI (`/web`)

- [x] Search all chats matches visible messages and titles, filtered by folder and provider. Task center groups open sessions and workflow tasks and provides stop and recovery actions.
- [x] Analytics → Usage shows recorded input, output, cache reads and writes by model and turn. Claude Code cost figures are shown when available. Older records without attribution are excluded from totals.
- [x] New session profiles store folder and host preferences. The web form applies provider, model and effort preferences. Local web and terminal launches restrict MCP servers to the saved subset.
- [x] This chat → View changes groups recorded edits by file and links to the originating turns. Compare answers displays saved answers or starts two isolated tool-free requests.
- [x] Optional failover between the Codex and OpenAI API relays requires the exact same model ID and a quick 429 or 529 rejection before streaming. Only eligible text requests from regular sessions can switch. Comparison and handoff launches are excluded.

- [x] Pin a reply, add an optional note and jump back from the chat's pin list. Rewound replies are marked unavailable. Pins stay on this device for localhost and in page memory on shared servers.
- [x] Search tool calls by name, status and file path. Identical retries retain their individual outcomes and link to the same grouped card. Missing records are marked unknown.

- [x] Star models in the chat footer without switching models. The picker remembers five distinct manual choices across providers and shows those available for the current provider.

- [x] Open Commands with Ctrl+K, Cmd+K or the top bar's ⌘ button. Search by action or open chat title, then use the arrow keys and Enter.
- [x] Keyboard shortcuts can be changed in Settings: Commands, New chat, chat search, tool search, the prompt library and tab switching, each with a searchable action list, a captured combination, clear, restore-one and Reset all. A collision is named before saving and the other action gives the combination up; a combination that only carries modifiers, or one the browser or an editor owns, is refused. Ctrl+K stays on Commands. Shortcuts stay in this browser on a local address, in this session's memory on a shared server, and the command and button hints follow a change at once.
- [x] Export Markdown saves the current chat's user and assistant text and attachment names. Visible text can include sensitive information. Tool payloads, thinking blocks and attachment bytes are omitted.
- [x] Diagnostics previews a JSON report with bridge reachability, release version when available, platform family and provider counts. Copy or download it locally.
- [x] Prompt library: create, edit, rename and delete named Markdown templates with {{name}} variables; insert one at the message caret without sending. Templates stay in this browser on a local address, in this tab's memory on a shared server, and the variables are asked once each.

- [x] Browser sessions: one headless Claude Code process each, streamed over SSE with resume from the last event
- [x] Chat with markdown, tool cards, diff cards, todo list, notices and a status band
- [x] Permission cards: allow, allow always, deny
- [x] Right panel with Environment and the Context breakdown (`/context`)
- [x] Providers FreeRouter, Codex, Claude and API keys; Codex sessions use the real context window
- [x] Connections modal (`#providers`): Codex sign-in and tier models, router and API-key setup with model suggestions, a default model per provider, and a connection test per provider
- [x] Cost is shown for Claude sessions only; the bridge keeps a rotating log in `~/.claude-bridge/log/bridge.log`
- [x] "This chat" in the side panel: press Change folder to pick another one (Windows folder dialog); the session restarts there and its conversation moves to that folder's Claude Code project
- [x] Settings dialog, inline rename in the chat header and close session; sessions reload as stopped and resume on the next message
- [x] Same-origin only: loopback `Host`, same-origin `Origin`, `X-Bridge-UI` header on changes
- [x] `web.bat` and `setup.bat` (option 8) open the page
- [x] A router that does not answer at launch gives way to Codex, then Claude (`cli.bat` and the web UI resume); `/health` reports `login`
- [x] `cli.bat` folder prompt: B opens the Windows folder dialog
- [x] Switch provider in a running session (like `/bridge` in the terminal); a provider that cannot be reached is an error
- [x] Auto model in the web UI, in the chat and when starting a session, as in the terminal band: the light tier picks Light, Standard or Heavy for each request, on FreeRouter too; never Extreme. Settings name the provider and model that pick
- [x] Saved terminal conversations: continue one with the folder, provider, tier and permission mode it used; delete one to the Recycle Bin (`tools/recycle.ps1`, shared with `cli.bat`); a notice when the provider changed
- [x] `web.vbs` runs `web.bat` with no console window at all
- [x] `web.bat` opens a loading page at once (`web/loading.html`) while it starts the bridge in the background (no terminal); a Stop bridge button in the web UI ends it and all sessions
- [x] Web UI: Restart bridge button; after a stop, a Start bridge button (`claudebridge://` link, registered at stop)
- [x] Update from the web UI: check, confirm, the bridge restarts on the new version and the page reloads (`tools/apply-update.ps1`)
- [x] Tabs: `Alt+Right` and `Alt+Left` open the next and the previous tab; the first request of a new conversation names the tab
- [x] The message box has the focus after the page opens, after a tab switch and on return to the window; a character typed anywhere else on the chat page goes into it
- [x] A tab dot shows only a permission (amber), a question (periwinkle) or a finished run not yet seen (green); the list of sessions is polled every 3 s for the tabs that are not open
- [x] While a run goes on, one live line at the end of the conversation shows what runs now ("Running sleep 50s", else "Working") with its time; its chevron opens the task list
- [x] A Tasks block at the end of the conversation shows the task list (Claude Code's `TaskCreate` and `TaskUpdate`, as in the quiet view of `cli.bat`); web sessions turn the task tools on (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1`) and ask the model to keep the list
- [x] Each request shows when it was sent. Each answer shows its reply time and model ("Replied in 4m 26s · 9:45 AM · provider · model"), and below it a tag with the speed for each model that answered, on every provider; the line is saved in `ccb-turns.jsonl` beside the conversation, so it survives a bridge restart. Turns without a saved line get one from the transcript: provider, model and time, FreeRouter's real models and speeds while it still remembers them, else an estimated speed marked `~`. The Working line names the provider and model from the start and shows the speed: an estimate marked `~` while an answer streams, the measured one after it (FreeRouter: the one it measures, after each answer). Background work stays visible after a reply, and checklist items advance through task tools.
- [x] The message box grows with its text, up to about 38% of the window height
- [x] The message box paints `/commands`, `@paths`, `code`, **bold**, *italic* and fenced code blocks while you type; three backticks at the start of a line add the closing fence
- [x] Bulleted and numbered lists and tables in the message box and in an edited request: buttons, Shift+Enter for the next item or row, Tab and Shift+Tab to indent or to walk the cells; cells copied from a spreadsheet become a table. The table button picks a size for a new table, and adds or deletes rows and columns of the one with the caret; the × at the edge of a row or column deletes it, and Ctrl+Z brings it back. Lists are indented with a smaller line height, and code has its own smaller font. The message is sent as Markdown
- [x] Answers show charts, drawings and small pages (`svg artifact` and `html artifact` blocks) and files of the project folder in place
- [x] The new session form starts on the folder chosen last, also when no session was started there, and a clock button lists the 10 recent folders
- [x] The message box slash menu lists built-in commands and the Claude Code skills for the session folder, with an autocomplete placeholder that Tab, Enter or Right Arrow accepts
- [x] Up in an empty message box loads earlier user messages; Up and Down step through them with a position counter
- [x] Context and plan-limit rings in the chat header reveal their labels and reset times on hover; the context ring opens "This chat" in the side panel
- [x] Attach files: pictures (png, jpeg, gif, webp, 5 MB) and text files (200 KB), up to 5, as tiles above the box (button, paste or drag); pictures go to Claude as image data, text files are written into the message
- [x] Buttons under a request (retry: rewind into the box, edit in place, copy, fork) and under the last reply of a turn (copy, fork, pin, read aloud); fork copies the whole conversation with `--fork-session`
- [x] A finished turn folds its thinking and tool calls into one closed line that names them ("Ran 2 commands, edited a file"); a running turn shows them as they happen; a session restored after a bridge restart replays its saved conversation, as does resuming one
- [x] The steps beside the answers hide and show with the arrow on their heading; hidden, each turn keeps one line ("39 steps 2m 42s") and the answer takes the full width. The choice covers every turn and is kept in the browser; on a narrow page each turn opens on its own
- [x] Several waiting approvals or questions page as "1 of 3"; the tab dot, a desktop notification (else a beep and the tab title) tell of an approval, a question or a finished run
- [x] Settings controls desktop alerts for approvals, questions and completed work. Use Mute alerts in This chat to silence one chat while keeping unread marks. Browser permission is requested only when you press Allow. Localhost saves preferences on this device. Shared servers keep them in memory until sign-out or reload.
- [x] Each plan limit shows its time left and local reset time, recomputed when the page wakes; a missing reset time shows unknown, an expired one shows awaiting refresh, and no quota is ever inferred or extra model traffic generated
- [x] Bypass permissions auto-allows every tool request; `AskUserQuestion` is declined with a note to continue without asking, since the web UI cannot answer it
- [x] Chats in the side panel can be picked together: the box at the left of a row, Ctrl and Shift click, or Select in the right-click menu. "Close" then closes the open ones and leaves the rest; the bin button also moves the closed ones to the Recycle Bin
- [x] The saved conversations list is newest first by the last request or response, with Ctrl, Shift and Ctrl+Shift selection as in Explorer and one background delete to the Recycle Bin; sessions on a router get a `ccb-providers/origin` record so they show in the list
- [x] On phones, dialogs and menus open as sheets at the bottom of the screen, text and fields are larger, and the chat and start screen fill the page without a frame. The chat has one bar with its name, a one-line message box and one row of choices below it; the chats panel stands in for the tabs, and its button shows a dot when another chat needs you
- [x] Sessions run in a Forge sandbox or on any Linux server over SSH, each connection with its own server, port, user and project folder, or with an entry of your SSH config. A connection can be tested, changed and removed, and a server's identity forgotten after a new installation. See [Forge and other SSH servers](forge.md)
- [x] The welcome card switches off like a CRT while a session opens, the bridge icon of `web/loading.html` morphs into the first screen, and the page stays hidden until its first render (no flicker)


## Session reliability and orchestration

- The shared session guard escalates repeated identical results and permission denials to a per-agent tool circuit. A new user prompt resets it. The web runner also requests an interrupt when the circuit opens; no provider switch or permission bypass occurs.
- CLI and web sessions include an explicit selected working directory and enclosing repository hint. The web session environment displays the detected Git root. Use a new session when switching projects; a resumed conversation keeps its original directory.
- Bridge auto-compaction in the web activity panel stores its threshold per session and triggers Claude Code's native `/compact` when a context report crosses it. Native Claude Code context limits still apply to terminal and web sessions.
- Web turns persist metadata-only checkpoints and cumulative counters; the activity panel's Analytics report shows them, together with the CLI and web analytics and the developer diagnostics. The original transcript remains the conversation/task-history authority.
- Task workflow in the activity panel stores a project-scoped task list with explicit prerequisites, tier and owned files. Start each task explicitly in a separate session on the parent provider; approve completion after checking its work. Concurrent overlapping ownership within the workflow is refused. Delegates do not create or run tests. The orchestrator owns verification.
- FreeRouter selects models and handles quotas; OmniRoute and FreeLLMAPI are reached only through it.

### Local session intelligence
- CLI and web share bounded shell/search output compression, fresh-result read awareness, numeric argument repair and project-aware context retention guidance. Failed/structured results and permission decisions are preserved.
- Web checkpoints record interrupted turns, successful file-edit paths, classified failures, task counts and measured context. Predictions are approximate; long-running tools are flagged in analytics, not killed automatically.
- Task workflow accepts an ordered JSON plan (dependencies reference earlier task titles), shows dependency waves, checks overlapping declared ownership across workflows, retains child edit summaries and optional review notes, and reports a read-only Git workspace snapshot at approval. Git changes are not attributed to individual tasks.
- CLI and web local analytics sample recent Claude Code transcript metadata (including unmarked sessions), shown in the Analytics report of the session panel and by `python -m tools.session_insights`; use `--diagnostics` for local component availability. No network probes or router model selection; actual router capabilities and model exhaustion remain managed by FreeRouter.

### Shared native and web session policy
- The terminal launcher and web runner use `src/ui/session_policy.py` for project instructions, context thresholds and cooldown, and `src/ui/checkpoint.py` for checkpoint updates. Native turns use a thin session-guard adapter; browser turns use streamed events. The conversation's metadata-only `ccb-session.json` sidecar preserves checkpoint and compact preference on resume; the web session index remains a mirror for existing tabs. Do not open the same Claude conversation in both frontends simultaneously.
- In a terminal launched via `cli.bat`, use `/bridge-session health`, `/bridge-session threshold 80` (0 or 30 to 100 in steps of 5; 0 disables Bridge compaction), `/bridge-session context` (native MCP breakdown when the command returns a context report), `/bridge-session analytics`, or `/bridge-session diagnostics`. Native checkpoints are reconciled at turn boundaries from a bounded transcript sample; interrupted or crashed turns do not replay automatically.
- `/bridge-session workflow list`, `workflow import <JSON-array>`, `workflow start <task-id>`, `workflow inspect <task-id>`, `workflow stop <task-id>`, `workflow complete <task-id> [review]` and `workflow reset <task-id>` all use the web server's workflow controller and store. Start the local bridge with `setup.bat start` if needed. Starting is explicit; native-launched children use default permissions and the selected provider, not an underlying router model. Open the listed child link for its full chat; permission prompts can also be answered from the terminal. Plans created after this change follow the Claude conversation; existing web-tab plans are preserved.

### Aligned live monitoring, permissions and MCP
- Both adapters update metadata-only tool start/finish checkpoints during execution; active-tool duration includes permission waiting. The terminal persists tool events through its serialized sidecar adapter, and the web runner emits them through SSE. No command text or result contents are written by live telemetry.
- Delegated tool permissions can be listed with `/bridge-session workflow permissions <task-id>` and answered once with `/bridge-session workflow allow <task-id> <request-id>` or `workflow deny <task-id> <request-id> [reason]`. Both frontends use the same permission resolution handler; no permanent rule is added by the terminal command. Interactive child questions retain Claude Code's existing UI behavior.
- Native shell execution deadlines are supplied by the shared session-guard (120 seconds by default; optional startup `BRIDGE_TOOL_TIMEOUT_MS` from 1 to 600 seconds in milliseconds; explicit tool timeouts remain intact). MCP calls use Claude Code's documented `MCP_TOOL_TIMEOUT` (300 seconds by default, honor a startup override) and generated per-server deadlines suitable for each built-in tool, including 630 seconds for video. Unlike a Promise race, these use the tool host's deadline mechanism. Detached/background work, remote side effects and tools without a cancellation contract are not force-killed or automatically retried.
- The MCP modal and `/bridge-session mcp list` show each built-in tool's estimated serialized descriptor size, flag large descriptors and display its execution deadline. Terminal `mcp enable <server-id>` / `mcp disable <server-id>` edit the same catalog switches as web; each built-in server supplies one tool. Changes apply to new sessions. Third-party MCP descriptors are not inspected or rewritten; no model or combo is switched.

### Handoff and recovery
- Session handoff (This chat → Hand off session, or the `bridge:handoff` window event) builds an editable handoff from the session row and its metadata-only checkpoint: goal, decisions, completed work, changed paths, failed checks and next action. The exact outgoing text is previewed, sections can be excluded, and the destination provider, model, effort, folder and title are confirmed before sending. Only the confirmed text and destination travel; the full transcript, credentials, permissions and queued commands stay behind. One operation ID makes at most one destination: a repeated confirmation returns the first result instead of launching again, and a stale checkpoint revision is refused.
- Smart recovery (This chat → Recover session, or the `bridge:recovery` window event) reconciles an interrupted checkpoint with live state before showing anything. A disconnected browser alone is not a failed run; only a resting session whose checkpoint never finished is offered recovery. It lists the last confirmed edits, uncertain tools and outstanding tasks, and offers inspect, edit-and-continue, hand off or dismiss. A tool that may have run, an expired approval or an open turn requires inspection and cannot be continued directly. Nothing is replayed or sent automatically, and the original session stays unchanged if recovery fails.
- Both use `POST /web/api/sessions/{id}/handoff` and `/recovery` (drafts are `GET` on the same paths), share one continuation guard, and reuse the normal session launch, so a handoff appears in the chat list as an ordinary linked session.
