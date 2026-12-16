# ClaudeBridge protocol

How the bridge maps Anthropic Messages to the Codex backend and back. Taken from `openai/codex` and `raine/claude-code-proxy` source and checked live.

## Protocol facts

Taken from `openai/codex` and `raine/claude-code-proxy` source on 2026-11-27. The live check accepted the URL, the headers and the standard request shape.

- URL: `https://chatgpt.com/backend-api/codex/responses`, POST, SSE only (`stream: true`), `store: false`.
- Headers: `authorization: Bearer <access_token>`, `ChatGPT-Account-Id: <account_id>`, `originator`, `user-agent`, `openai-beta: responses=experimental`, `session-id`, `accept: text/event-stream`.
- Never send `max_output_tokens` or `temperature`.
- Login file `auth.json`: `tokens.access_token`, `tokens.refresh_token`, `tokens.account_id`, `last_refresh`.
- Refresh: `POST https://auth.openai.com/oauth/token`, form fields `client_id=app_EMoamEEZ73f0CkXaXp7hrann`, `grant_type=refresh_token`, `refresh_token`. The response can carry a new refresh token. (Not checked live.)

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
| `document`, source `url` (PDF) | Downloaded by the bridge over http/https (max 32 MiB, no redirect to another scheme), then sent as a base64 PDF |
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

When the same call (name and arguments) has failed 3 times in a row, the newest `Error: ` output gets a `[claude-bridge]` note that tells the model to stop repeating it (`_repeat_note` in `src/request_map.py`). The model sometimes loops on a failing call; one real session ran 179 identical `ls` calls.

## OpenAI API route

`POST /openai/v1/messages` uses the same mapping and stream translation, against `<saved URL, default https://api.openai.com>/v1/responses` with the user's key (`src/openai_api.py`). No Codex headers. Claude ids take the OpenAI tier models. No key, a refused key (401) and a redirect are final; the API's 401 text is not passed on, because it quotes part of the key. A 400 about reasoning summaries is sent once more without `summary`, and a 400 about effort `max` with `xhigh`. `GET /quota` stays Codex only.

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
- A 5xx, or a 429 with a numeric `retry-after` of 5 seconds or less, is tried up to 3 times in total with a short wait; longer waits and a 429 without `retry-after` go to the client. Retries happen before any response headers leave the bridge, so no stream output can repeat.

Routes: `POST /v1/messages`, `POST /v1/messages/count_tokens`, `POST /openai/v1/messages`, `POST /openai/v1/messages/count_tokens`, `GET /health`, `GET /quota`. Other paths get 404. `count_tokens` maps the request like `messages` and returns `{"input_tokens": N}` from a local estimate (length / 4 plus fixed media costs), with no backend call. The request body limit is 64 MiB. The upstream stream is closed when the client disconnects.

All I/O is async. File reads and writes go through `asyncio.to_thread`. Never log or print tokens, headers or request bodies. Tests use `httpx.MockTransport`, no network.

Async tests call `asyncio.run`, so no test plugin is needed.
