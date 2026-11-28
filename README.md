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

1. Log in once: `run.bat login`. The login is stored in `%USERPROFILE%\.claude-codex-bridge`.
2. Check the backend: `uv run python -m tools.probe gpt-6.1-sol` (costs a little quota).
3. Start the bridge: `run.bat start`.
4. In another PowerShell window, go to your project folder and run `claude-codex.ps1` by its full path. Arguments go to `claude`.

Plain `claude` is unchanged.

## Settings

Environment variables, both optional: `BRIDGE_PORT` (29654) and `BRIDGE_AUTH_DIR` (`%USERPROFILE%\.claude-codex-bridge`). Change the models in `claude-codex.ps1`.

## Limits

No web search or other server tools, no thinking output, no reasoning replay between turns, no `count_tokens`, no PDF input.
