# ClaudeCodexBridge: design and implementation plan

Date: 2026-11-27. Status: all six tasks are done. The live check passed on 2026-11-28 with the standard request shape; Lite is not needed.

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

## Out of scope

Server tools other than web search, the model's full reasoning text, `/v1/models`, `/v1/messages/count_tokens` (optional: Claude Code estimates instead), WebSocket transport, an own OAuth login, Docker.

## Risks

- The Codex backend is not a public API. It can change or refuse this client at any time.
- OpenAI's terms for this use were not read. Read them before daily use.
- Each Claude Code request, background requests included, counts against the ChatGPT plan.
- Replayed reasoning is opaque: the bridge cannot check it, and it adds input tokens.
- Claude Code assumes a Claude context window. A smaller GPT window triggers the "prompt is too long" path.

## Protocol facts

Taken from `openai/codex` and `raine/claude-code-proxy` source on 2026-11-27. "Verify" means Task 6 must confirm it. Until then, build the standard shape and keep headers and shape easy to change.

- URL: `https://chatgpt.com/backend-api/codex/responses`, POST, SSE only (`stream: true`), `store: false`.
- Headers: `authorization: Bearer <access_token>`, `ChatGPT-Account-Id: <account_id>`, `originator`, `user-agent`, `openai-beta: responses=experimental`, `session-id`, `accept: text/event-stream`. (Verify.)
- Never send `max_output_tokens` or `temperature`.
- Login file `auth.json`: `tokens.access_token`, `tokens.refresh_token`, `tokens.account_id`, `last_refresh`.
- Refresh: `POST https://auth.openai.com/oauth/token`, form fields `client_id=app_EMoamEEZ73f0CkXaXp7hrann`, `grant_type=refresh_token`, `refresh_token`. The response can carry a new refresh token. (Verify.)
- Two request shapes exist. "Standard": top-level `instructions` and `tools`. "Lite", needed by some models: instructions and tools move into `input`. Codex source has no `instructions` field, so the standard shape must be verified.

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
  AGENTS.md  CLAUDE.md  README.md  .gitignore  pyproject.toml
  setup.bat               menu: start the server, log the bridge in, models, default project folder
  run.bat                 one terminal window: a tab asks for a folder and runs Claude Code, a tab runs the server
  claude-codex.ps1        sets the client variables for one run, then calls claude with the mods below
  mods/tier-picker/       Claude Code mod: model tier (or auto) and effort rows above the prompt
  mods/context-bar/       Claude Code mod: context window and plan limit bars above the prompt
  mods/push-current-branch/  Claude Code mod: drops the "branch first" sentence of the shell tool
  tools/probe.py          Task 6 live check
  src/auth.py             AuthStore: load, expiry, single-flight refresh, atomic write
  src/request_map.py      pure functions
  src/stream_map.py       StreamTranslator state machine
  src/upstream.py         CodexClient: headers, POST, SSE parsing, 401 retry
  src/errors.py           Anthropic-shaped errors
  src/app.py              routes, local-only guard
  src/reasoning.py        encrypted reasoning in and out of redacted_thinking blocks
  src/version.py          source fingerprint; /health reports "stale" for run.bat
  src/quota.py            plan use from the x-codex-{primary,secondary}-{used-percent,window-minutes,reset-at} headers;
                          the latest is served at GET /quota
  src/run.py              uvicorn on 127.0.0.1
  tests/test_auth.py  test_request_map.py  test_stream_map.py  test_app.py
```

All I/O is async. File reads and writes go through `asyncio.to_thread`. Never log or print tokens, headers or request bodies. Tests use `httpx.MockTransport`, no network.

Async tests call `asyncio.run`, so no test plugin is needed.

## Tasks

Run the tasks in order in one session. Before any `uv` command set `UV_CACHE_DIR=D:/User/.uv-cache` and `UV_LINK_MODE=copy`. Tasks 1 to 5 need no login and no network (except `uv sync`). The user logs in only in Task 6, after the code is finished.

### Task 1: skeleton and login store

- Create the project files, then `uv sync`.
- Write `src/auth.py` and `tests/test_auth.py` (fresh token is not refreshed, expiring token is, parallel callers refresh once, unknown keys survive the write, refresh failure leaves the file unchanged). Expiry comes from the `exp` claim of the access token. A missing `auth.json` gives an error that says to run `setup.bat`.
- Test: `uv run pytest -q tests/test_auth.py`

### Task 2: request mapping

- `src/request_map.py` per the request table, standard shape.
- Tests cover each table row and block order.
- Test: `uv run pytest -q tests/test_request_map.py`

### Task 3: stream mapping

- `src/stream_map.py` per the response table, including non-stream collection.
- Tests: text only, text then two tool calls, incomplete, failed, early end, usage.
- Test: `uv run pytest -q tests/test_stream_map.py`

### Task 4: upstream and server

- `src/upstream.py`, `src/app.py`, `src/run.py`. Routes: `POST /v1/messages`, `GET /health`. Other paths get 404.
- Request body limit 64 MiB. Close the upstream stream when the client disconnects.
- Tests: happy path, non-stream, 401 refresh and retry, 429 with `retry-after`, context length error, `Origin` and `Host` rejection, invalid JSON, non-`gpt-` model.
- Test: `uv run pytest -q tests/test_app.py`

### Task 5: client script and docs

- `claude-codex.ps1` sets, for its own process only: `ANTHROPIC_BASE_URL=http://127.0.0.1:29654`, `ANTHROPIC_AUTH_TOKEN=local`, `ANTHROPIC_DEFAULT_OPUS_MODEL`, `ANTHROPIC_DEFAULT_SONNET_MODEL`, `ANTHROPIC_DEFAULT_HAIKU_MODEL` (provisional ids until Task 6), `CLAUDE_CODE_ATTRIBUTION_HEADER=0`, `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`, and passes `--model sonnet` unless the caller gives a model. It restores the old values on exit. It does not edit `settings.json`.
- Finish `README.md` and `AGENTS.md`. Add `Brain/Projects/ClaudeCodexBridge.md` only if the user asks.
- Write `tools/probe.py`: one small request in the standard shape with one tool. Print only the HTTP status, event types and error text.
- Test: `claude-codex.ps1` restores the variables (run it with a stub `claude`).

### Task 6: login, live probe, smoke test (needs the user)

- The user runs `setup.bat` once. It logs in and checks that the normal Codex CLI login still works. If it does not, stop and report.
- Run `tools/probe.py`. It costs plan quota. Record the working model ids, headers and shape in `README.md`, and put the ids into `claude-codex.ps1`.
- If only the Lite shape works, or the backend refuses the honest `originator`, stop and ask the user.
- Smoke test with the server running: `.\claude-codex.ps1 -p "Read pyproject.toml and name the dependencies"`. It must call a tool and answer.
