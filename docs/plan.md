# ClaudeCodexBridge: design

Written 2026-11-27, built and checked live on 2026-11-28.

## Goal

Run the Claude Code CLI against a ChatGPT subscription. A local server speaks the Anthropic Messages API on one side and the Codex backend on the other.

```
claude  ->  POST /v1/messages  ->  bridge (127.0.0.1:29654)  ->  chatgpt.com/backend-api/codex/responses
```

## Decisions

| Topic | Decision | Reason |
|---|---|---|
| Place | `AI/ModelEngines/ClaudeCodexBridge`, own git repo | Chosen by the user. Not part of `ConversationGateway`: that has the opposite shape and byte-parity rules |
| Port | 29654 | Free port in the `29600-29899` block |
| Runtime | Native Windows, no Docker | Reads a login file of this Windows user |
| Network | Binds `127.0.0.1` only, hard-coded | It spends the plan quota and needs no remote caller |
| UI, database | None | No setting changes at run time. The ServiceHub rule exempts a service with no UI; it still has `/health` |
| Model choice | The client sends GPT model ids (`ANTHROPIC_DEFAULT_*_MODEL`); `setup.bat models` saves the choice per tier in `models.json` | No model map in the bridge. The user chose a file over a database and web UI (2026-11-28) |
| Login | Its own `CODEX_HOME`: `%USERPROFILE%\.claude-codex-bridge` | The bridge owns that refresh token, so it cannot break the normal Codex CLI login |
| Client key | None. Requests with an `Origin` header or a non-loopback `Host` get 403 | Blocks browser pages and DNS rebinding. Other processes of this user can read the login file anyway |
| Identity | `originator: claude-codex-bridge` | Do not pose as the official client |
| Dependencies | `starlette`, `uvicorn`, `httpx`; dev: `pytest` | |

Environment (all optional): `BRIDGE_PORT` (29654), `BRIDGE_AUTH_DIR` (`%USERPROFILE%\.claude-codex-bridge`).

## Direct router sessions

FreeLLMAPI and OmniRoute expose Anthropic Messages directly. `run.bat` options 3 and 4 bypass bridge startup. The launcher checks the authenticated model catalog, sets the router root as `ANTHROPIC_BASE_URL`, and gives the child Claude process a bearer token with no inherited API key. Setup saves the URL, four tier IDs, context window and Windows DPAPI-encrypted key in the user's `routers.json`. Both default hosts use plain HTTP over the LAN. FreeLLMAPI warns that pooling free accounts may violate provider terms. [FreeLLMAPI API](https://github.com/tashfeenahmed/freellmapi/blob/main/docs/en/api/01-rest-api.md#anthropic--claude-clients), [FreeLLMAPI disclaimer](https://github.com/tashfeenahmed/freellmapi#disclaimer), [OmniRoute Claude Code configuration](https://github.com/cheaper-inference/OmniRoute/blob/main/docs/guides/CLAUDE-CODE-CONFIGURATION.md), [OmniRoute routing IDs](https://github.com/cheaper-inference/OmniRoute/blob/main/docs/routing/AUTO-COMBO.md)

Router sessions use permission mode `default` unless the caller gives a permission option. This avoids choosing auto permission checks backed by a router-selected model. The tier picker supports duplicate tier IDs and the context bar skips plan-limit requests and rows.

Claude Code's `SessionStart` hook receives the transcript path on startup and after `/clear`. The mod records the router origin there in the same-name session directory, then associates assistant row UUIDs with the router and requested model via `session.append`. This keeps origin distinct from the last answer's provider even when the reply echoes a Claude ID. A `--fork-session` fork gets no origin and no records, but keeps the row UUIDs (checked 2026-11-29 on 2.1.332): answers are looked up in the records of every conversation in the project folder, and the list saves the origin it finds that way, so it survives deleting the parent. A fork that was never listed before its parent is deleted outside the list falls back to the model id. The existing prefix inference still handles legacy Codex and Claude answers. Recycle Bin deletion already includes the same-name directory. [Claude Code hook reference](https://code.claude.com/docs/en/hooks#sessionstart)

A running session switches through `mods/provider-picker`: it asks `tools/switch-provider.ps1` for the provider's variables (`tools/provider-env.ps1` builds them for the launcher too), points `ANTHROPIC_BASE_URL` at a dead end, sets the others with `$.env.set`, sets the address last, and runs `/model <tier>` from a timer. Checked 2026-11-29 on 2.1.332 with loopback servers and a made-up login: the next request follows the new address and credentials, a removed token gives back the login, and model and context window follow; a turn that already runs keeps its model and effort. `/model` cannot run inside the hook of another command.

Switching keeps transcript contents intact. FreeLLMAPI can return thinking blocks with empty signatures. Claude Code may replay such a block when switching and the destination API may reject it. The Codex mapper drops Anthropic thinking blocks. [FreeLLMAPI Anthropic route](https://github.com/tashfeenahmed/freellmapi/blob/main/server/src/routes/anthropic.ts)

## Out of scope

Server tools other than web search, the model's full reasoning text, `/v1/models`, `/v1/messages/count_tokens` (optional: Claude Code estimates instead), WebSocket transport, an own OAuth login, Docker.

## Risks

- The Codex backend is not a public API. It can change or refuse this client at any time.
- OpenAI's terms for this use were not read. Read them before daily use.
- Each Claude Code request, background requests included, counts against the ChatGPT plan.
- Replayed reasoning is opaque: the bridge cannot check it, and it adds input tokens.
- Claude Code assumes a Claude context window. `claude-codex.ps1` gives it the GPT one from Codex's model list; with a model that list does not know, a smaller window triggers the "prompt is too long" path.

## Protocol facts

Taken from `openai/codex` and `raine/claude-code-proxy` source on 2026-11-27. The live check accepted the URL, the headers and the standard request shape.

- URL: `https://chatgpt.com/backend-api/codex/responses`, POST, SSE only (`stream: true`), `store: false`.
- Headers: `authorization: Bearer <access_token>`, `ChatGPT-Account-Id: <account_id>`, `originator`, `user-agent`, `openai-beta: responses=experimental`, `session-id`, `accept: text/event-stream`.
- Never send `max_output_tokens` or `temperature`.
- Login file `auth.json`: `tokens.access_token`, `tokens.refresh_token`, `tokens.account_id`, `last_refresh`.
- Refresh: `POST https://auth.openai.com/oauth/token`, form fields `client_id=app_EMoamEEZ73f0CkXaXp7hrann`, `grant_type=refresh_token`, `refresh_token`. The response can carry a new refresh token. (Not checked live.)
- Two request shapes exist. "Standard", which the bridge sends: top-level `instructions` and `tools`. "Lite": instructions and tools move into `input`. Not built: no model tried so far needed it.

## Request mapping (Anthropic to Codex)

| Anthropic | Codex |
|---|---|
| `model` | A `gpt-` id passes. A `claude-` id takes the model of its tier. Anything else gets 400 |
| `system` (string or text blocks) | `instructions`, joined with blank lines |
| message with role `system` | input message, role `developer` |
| user `text` | `input_text` |
| user `image` (base64 or url) | `input_image` |
| `tool_result` | `function_call_output` with `call_id` = `tool_use_id`. Images and PDFs follow in a user message. `is_error` prefixes `Error: ` |
| `document`, base64 PDF | `input_file` with `filename` and a `data:application/pdf;base64,` `file_data` |
| `document`, source `text` | `input_text` |
| assistant `text` | `{"role": "assistant", "content": [{"type": "output_text", "text": ...}]}` |
| assistant `tool_use` | `function_call` with `call_id`, `name`, JSON `arguments` |
| `redacted_thinking` made by this bridge for the same model | `{"type": "reasoning", "summary": [], "encrypted_content"}`, kept only when an answer or tool call follows |
| `thinking`, other `redacted_thinking` | Dropped |
| `thinking` enabled or adaptive, no web search | `include: ["reasoning.encrypted_content"]` |
| `thinking` enabled or adaptive, `display` not `omitted` | `reasoning.summary: "auto"` |
| 400 about encrypted content | Sent once more without reasoning items |
| tool with `input_schema` | `{"type": "function", "name", "description", "parameters", "strict": false}` |
| server tool `web_search*` | `{"type": "web_search", "external_web_access": true}`, `allowed_domains` as `filters`; `blocked_domains` gets 400; a forced choice of it alone becomes `required` |
| other server tool (typed, no `input_schema`) | Dropped |
| `tool_choice` auto / any / none / tool | `auto` / `required` / `none` / `{"type": "function", "name"}` |
| `disable_parallel_tool_use` | `parallel_tool_calls: false` |
| `output_config.effort` | `reasoning.effort`; `low` to `max` pass; anything else becomes `medium`. A request without `thinking` for the haiku-only model gets `low` |
| header `x-claude-code-session-id` | `session-id` header and `prompt_cache_key` |
| `output_config.format` (json_schema) | `text.format`, `strict: false` |
| tool name longer than 64 characters | Shortened with a hash; the response maps it back |
| other user blocks and document sources | A text note that the block was omitted |
| `max_tokens`, `temperature`, `cache_control`, other fields | Ignored |

Block order stays the same. Pending user text is flushed before a `function_call_output`.

## Response mapping (Codex to Anthropic)

| Codex event | Anthropic event |
|---|---|
| (stream accepted) | `message_start` |
| `response.output_text.delta` | `content_block_start` (first delta), then `content_block_delta` `text_delta` |
| `response.output_item.done`, message | `content_block_stop` |
| `response.output_item.added`, `function_call` | `content_block_start` `tool_use` |
| `response.function_call_arguments.delta` | `content_block_delta` `input_json_delta` |
| `response.output_item.done`, `function_call` | Any arguments not sent yet, `content_block_stop`; a call that was not announced is sent whole |
| `response.reasoning_summary_text.delta` | `thinking` block, `thinking_delta`; a new `summary_index` starts a paragraph. Closed with the signature `ccb1-summary`: Claude Code drops a signed block under another model, but kept an unsigned one (checked 2026-11-28) |
| `response.output_item.done`, `reasoning` with `encrypted_content`, when asked for | `redacted_thinking` block, `data` = `ccb1:<model>:<content>` |
| `response.completed` | `message_delta`, `message_stop` |
| `response.incomplete` | Same, with `max_tokens` or `refusal` from `incomplete_details.reason` |
| `response.failed`, `error`, stream ends early | `error` event |
| Nothing to send for 15 s (silent backend, or only ignored events) | `ping` |
| No upstream response headers for 15 s | Stream starts with `message_start`, then `ping`; a later HTTP failure becomes an `error` event |
| All other events | Ignored |

- `stop_reason`: `tool_use` if any tool call, else `end_turn`, unless the incomplete case applies.
- Usage: `cache_read_input_tokens` = cached tokens; `input_tokens` = input minus cached; `output_tokens` = output.
- `stream: false` requests: collect the same events and return one Message JSON.
- HTTP errors: return `{"type": "error", "error": {"type", "message"}}` with the upstream status. Pass an integer `retry-after` through. A context length error becomes 400 `invalid_request_error` with a message that starts `prompt is too long`.
- A used-up plan limit (`usage_limit_reached`, `usage_not_included`, `insufficient_quota`): 429 with `x-should-retry: false`, plus the reset time from `resets_at`.
- On 401, refresh once and retry once.

## Files

```
ClaudeCodexBridge/
  AGENTS.md  CLAUDE.md  README.md  .gitignore  .gitattributes  pyproject.toml
  setup.bat               menu: start the server, log the bridge in, models, default project folder, quiet view
  run.bat                 one terminal window: a tab asks for a folder and runs Claude Code, a tab runs the server
  claude-codex.ps1        sets variables, settings and mods for one run, then calls claude; --plain skips the bridge
  bridge-settings.json    Claude Code settings of a bridge run
  bridge-quiet-settings.json  the same in quiet view
  quiet-settings.json     quiet view for a --plain run
  models.default.json     default GPT model per Claude tier
  mods/tier-picker/       Claude Code mod: model tier (or auto) and effort rows above the prompt
  mods/context-bar/       Claude Code mod: context window and plan limit bars above the prompt
  mods/provider-picker/   Claude Code mod: moves a running session to another provider
  mods/push-current-branch/  Claude Code mod: drops the "branch first" sentence of the shell tool
  tools/models.ps1        reads and edits the tier models; context window from Codex's model list
  tools/provider-env.ps1  the variables and context window of a Codex or router session
  tools/switch-provider.ps1  gives the provider mod those variables; starts the bridge if needed
  tools/routers.ps1       edits DPAPI-backed router settings, checks catalog and starts the native child
  tools/conversation-provider.ps1  reads router sidecar metadata and legacy answer model IDs
  tools/pick-conversation.ps1  filters C and R by starting provider; recycles selected conversations
  tools/router_check.py   runs the Windows launcher against loopback-only Anthropic fixtures
  tools/stop-bridge.ps1   stops the bridge on the port, for a restart
  tools/probe.py          live check of the backend (costs plan quota)
  tools/update_check.py   checks an updated Claude Code against a fake backend
  src/auth.py             AuthStore: load, expiry, single-flight refresh, atomic write
  src/request_map.py      pure functions
  src/stream_map.py       StreamTranslator state machine
  src/upstream.py         CodexClient: headers, POST, SSE parsing, 401 retry
  src/errors.py           Anthropic-shaped errors
  src/app.py              routes, local-only guard
  src/reasoning.py        encrypted reasoning in and out of redacted_thinking blocks
  src/tiers.py            tier models, for a request that names a Claude id
  src/version.py          source fingerprint; /health reports "stale" for run.bat
  src/quota.py            plan use from the x-codex-{primary,secondary}-{used-percent,window-minutes,reset-at} headers;
                          the latest is served at GET /quota
  src/run.py              uvicorn on 127.0.0.1
  tests/test_auth.py  test_request_map.py  test_stream_map.py  test_app.py
  tests/windows/          checks of run.bat, setup.bat and the bridge process
```

Routes: `POST /v1/messages`, `GET /health`, `GET /quota`. Other paths get 404. The request body limit is 64 MiB. The upstream stream is closed when the client disconnects.

All I/O is async. File reads and writes go through `asyncio.to_thread`. Never log or print tokens, headers or request bodies. Tests use `httpx.MockTransport`, no network.

Async tests call `asyncio.run`, so no test plugin is needed.
