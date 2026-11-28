# ClaudeCodexBridge

Runs the Claude Code CLI against a ChatGPT subscription.

```
claude  ->  bridge (127.0.0.1:29654)  ->  chatgpt.com/backend-api/codex/responses
```

**Status: works.** Checked live on 2026-11-28 with Claude Code 2.1.302: `gpt-6.2-sol`, `gpt-6.1-sol` and `gpt-5.6-terra` answered with a tool call, and Claude Code read a file through the bridge on `gpt-6.1-sol`. The standard request shape and the headers in `src/upstream.py` were accepted, with `originator: claude-codex-bridge`.

## Warnings

- The Codex backend is not a public API. It can change or refuse this bridge at any time.
- Check that OpenAI's terms allow this use before you rely on it.
- Anthropic does not support non-Claude models behind a gateway.
- Every Claude Code request, background requests included, counts against your ChatGPT plan.

## Use

Needs `uv`, the Codex CLI and Claude Code.

1. Log in once: `setup.bat login`. The login is stored in `%USERPROFILE%\.claude-codex-bridge`.
2. Start `run.bat` (double-click, or call it by its full path). It asks for the project folder; Enter keeps the current one. It then starts the bridge in a minimized window if needed, and Claude Code. Arguments go to `claude`.

Close the minimized window to stop the bridge. `setup.bat start` runs the bridge alone.

Check the backend after a failure: `uv run python -m tools.probe gpt-6.1-sol` (costs a little quota).

Plain `claude` is unchanged.

## Models

`setup.bat models` asks which GPT model replaces each Claude tier. The choice is saved in `models.json` (not tracked) and used by the next session.

| Tier | Default |
|---|---|
| opus | `gpt-6.2-sol` |
| sonnet (session start) | `gpt-6.1-sol` |
| haiku (background tasks) | `gpt-5.6-terra` |
| fable | `gpt-6.2-sol` |

Check a new id with `uv run python -m tools.probe <model>`. Not every listed model has to work through the bridge.

A plugin or agent that names a full Claude id (`claude-sonnet-5-5`) gets the model of that tier.

## Context window

`claude-codex.ps1` sets `CLAUDE_CODE_MAX_CONTEXT_TOKENS` from the model list Codex cached (`models_cache.json`): the smallest usable window of the opus, sonnet and fable models and the start model. An unknown model leaves it unset. Set the variable yourself to override it.

## Errors

The bridge window prints one line per failed request: status and message, never tokens or request bodies.

## Settings

Environment variables, both optional: `BRIDGE_PORT` (29654) and `BRIDGE_AUTH_DIR` (`%USERPROFILE%\.claude-codex-bridge`).

## Limits

No web search or other server tools, no thinking output, no reasoning replay between turns, no `count_tokens`, no PDF input.
