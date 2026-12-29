# ClaudeBridge

Run the Claude Code CLI on GPT models. ClaudeBridge is a small local server that speaks the Anthropic Messages API and forwards requests to the Codex backend with your own ChatGPT login. It can also use free models through a self-hosted [FreeRouter](https://github.com/ScutiModelEngines/FreeRouter), or run Claude Code on your own API key (MiniMax, DeepSeek, OpenAI or Anthropic).

```
claude  ->  bridge (127.0.0.1:29654)  ->  chatgpt.com/backend-api/codex/responses
```

Runs natively on Windows, without Docker or a database. The web UI (`/web`) is served by the bridge itself. To open it from other devices, there is a [server version](docs/server.md) for Docker on Linux. Both can run sessions in [Forge sandboxes and on other servers over SSH](docs/forge.md).

## Warnings

- The Codex backend is not a public API. It can change or refuse this bridge at any time.
- Check that OpenAI's terms allow this use before you rely on it.
- Anthropic does not support non-Claude models behind a gateway.
- Every Claude Code request, background requests included, counts against your ChatGPT plan.

## Install

1. Download `ClaudeBridge-<version>.zip` from the [latest release](https://github.com/ScutiModelEngines/ClaudeBridge/releases/latest) and extract it, or clone the repo.
2. Run `setup.bat`. It checks for `uv`, Claude Code and the Codex CLI and offers to install what is missing with winget. If it installs something, open a new window and run `setup.bat` again.
3. In the `setup.bat` menu, pick **2** to log in with your ChatGPT account. The login is the bridge's own, apart from the normal Codex CLI one.

## Use

Run `cli.bat` for terminal sessions, or `web.bat` for the web UI (a `.bat` always flashes a console window; double-click `web.vbs` instead for none at all). `cli.bat` opens a Windows Terminal window named `claude-bridge` with a tab for the bridge and one tab per session. `web.bat` opens the browser at once on a loading page, starts the bridge in the background (no terminal) and moves to `http://127.0.0.1:29654/web/`; the page has buttons to update ClaudeBridge and to stop the bridge.

While the bridge runs, right-click its Windows tray icon and choose **Open ClaudeBridge** or **Stop ClaudeBridge**. Double-click the icon to open the web UI. Windows may show the icon under the taskbar's hidden-icons arrow.

1. Pick the project folder (Enter takes the default).
2. Pick the models: **F** FreeRouter, **1** Codex (default), **2** Claude, **5** MiniMax API, **6** DeepSeek API, **7** OpenAI API, **8** Anthropic API, **9** OpenRouter API.
3. Pick the conversation: Enter for a new one, `C` to continue the last one, `R` to choose from a list.

FreeRouter, Codex and OpenAI API need the local bridge. Plain `claude` is unchanged. Close the bridge tab to stop the bridge.

In a running session, type `/bridge` to open another session, or use the provider row above the prompt to switch provider and keep the conversation.

## Update

Three ways: run `update.bat`, pick option **7** in `setup.bat`, or press the update button in the web UI (opened by `web.bat`; it restarts the bridge and reloads the page). A git checkout fast-forwards to the latest release tag; a zip install copies the release zip over the folder. Your settings stay (`models.json`, `.defaultfolder`).

The web UI also has Restart and Stop buttons. After a stop, its **Start bridge** button opens a `claudebridge://` link. The bridge writes that link to your user registry (`HKCU\Software\Classes\claudebridge`) when you press Stop. Delete the key to remove it.

## Models

`setup.bat` option **3** picks which GPT model replaces each Claude tier. Defaults:

| Tier | Model |
|---|---|
| opus | `gpt-6.2-sol` |
| fable | `gpt-6.3-astra` |
| sonnet (session start) | `gpt-6.1-terra` |
| haiku (background tasks) | `gpt-6-luna` |

## FreeRouter

[FreeRouter](https://github.com/ScutiModelEngines/FreeRouter) is a separate self-hosted service that picks a free provider and model for each request. It replaces FreeModels, the router that was built into ClaudeBridge up to 0.15. Providers, routes, benchmarks and prices are managed on FreeRouter's own pages.

1. Run FreeRouter and create a client key on its **Keys** page.
2. Open **Connections → FreeRouter** in the web UI, or `setup.bat` option **6**, and enter the URL and the client key. The key is encrypted for your Windows user in `%USERPROFILE%\.claude-bridge\routers.json`. Plain HTTP sends it unencrypted: use a trusted network.
3. Pick **FreeRouter** in the web chat, or **F** in `cli.bat`, then a tier (**Light**, **Standard**, **Heavy**, **Extreme**) or a named model. A model without a free route shows **(Unavailable)**.

Requests go through the bridge to FreeRouter. While it works, the web UI's live line and the `cli.bat` prompt band show which provider and model answer. When the turn finishes, all of them are listed: after **via** under the web reply, and as **Answered by** in the prompt band. If FreeRouter is not set up or does not answer, only its own sessions are affected.

Old conversations made with FreeModels still open and continue on FreeRouter. The commands keep the old name (`--freemodels`, `/provider freemodels`); FreeRouter's models are `auto`, `light`, `standard`, `heavy`, `extreme` and `freerouter-<name>` for named models (old `freemodels-` IDs still work). `setup.bat learning` and the FreeModels panel are gone; the bridge no longer reads their old files in `%USERPROFILE%\.claude-bridge`.

The bridge no longer connects to OmniRoute and FreeLLMAPI itself: FreeRouter does. Older chats made on them open on FreeRouter at the same tier. The flags `--omniroute` and `--freellmapi` are gone, and their saved keys in `routers.json` are not used.

## Live model and speed

On every provider, while a turn runs, the web UI's live line and the `cli.bat` prompt band show the model of the last finished response and its output tokens per second (`<model> · 42 tok/s`): output tokens over the time from the first streamed piece to the end, so the wait for the first token is left out. When the turn finishes, each model's average over the turn and its input and output tokens follow the reply (web) and **Answered by** (prompt band), with all the tokens the request used: input, cached input and output of every step, subagents included. Per model, FreeRouter also counts subagents; the web UI on other providers counts the main conversation only. Cached input is read again at each step, so a long request shows a high number. FreeRouter shows its source and route model instead of the tier id.

## API keys

`providers.json` lists API providers: MiniMax API, DeepSeek API, OpenAI API, Anthropic API and OpenRouter API. Set the key with `setup.bat` option **6** or the web UI's Connections modal, which also sets up FreeRouter and Codex. Connections also has a **Default model** field for every provider: the model id its new sessions start on. The key is stored like FreeRouter's key, and the URL must use HTTPS (plain HTTP only on localhost). **Every request on these is billed to the API account**, not to a subscription.

- **OpenAI API:** Claude Code talks to the bridge (`/openai/v1/messages`), which adds the key and calls the public Responses API. The key never enters Claude Code. Tier models must be `gpt-` ids.
- **Anthropic API:** Claude Code talks to Anthropic directly, with the key as `ANTHROPIC_API_KEY` and Claude's own models. An interactive session may ask you to approve the key; if you decline, Claude Code uses your subscription login.
- **MiniMax and DeepSeek:** Claude Code talks to their Anthropic-style endpoints directly.
- **OpenRouter:** Claude Code talks to its Anthropic-style endpoint directly. The tiers start on Claude models; any OpenRouter id works in their place, such as `openai/gpt-6.2-sol`. Pick models that support tools, and set the context window to the smallest one of the four. OpenRouter itself promises full Claude Code support only for Claude models served by Anthropic.

## What the bridge adds

- **Provider row, model and effort controls, plan and context limits** above the prompt (mods in `mods/`).
- **Quiet view:** hides tool calls and shows the task list (`setup.bat` option 5).
- **Reasoning kept between turns** and shown as a short summary.
- **Web search** through the Codex web search.
- **Auto mode** checks made by the session's GPT model.
- **Push fix:** pushes to the current branch when you ask, instead of refusing on `main`.

Details of each: [docs/guide.md](docs/guide.md).

The web UI's **MCP servers** window connects your own MCP servers, has a ready-made entry for Roblox Studio, and switches ClaudeBridge's own servers on or off. Those give FreeRouter sessions web search, rerank, decisions, embeddings, speech, images and video through FreeRouter; all but search start off. [Details](docs/guide.md#mcp-servers)

## Safety

- The bridge listens on `127.0.0.1` only and refuses foreign `Origin` and `Host` headers. The [server version](docs/server.md) is reached from other devices and asks for a password instead.
- It never logs tokens, headers or request bodies. The bridge tab prints one line per request: status, model, token counts and plan use.
- Login data lives in `%USERPROFILE%\.claude-bridge` (`BRIDGE_AUTH_DIR` changes it).

## Settings

Environment variables, both optional: `BRIDGE_PORT` (29654) and `BRIDGE_AUTH_DIR`.

## Limits

No server tools other than web search, and no full reasoning text (a short summary only). `count_tokens` returns a rough local estimate without calling the backend. A PDF given by URL is downloaded by the bridge (http/https only, up to 32 MiB) and sent as a file.

## Development

```powershell
uv sync
uv run pytest -q
```

The web UI (Vue 3 and TypeScript) has its source in `frontend/`. Its build in `web/` is committed, so users need no Node; never edit `web/` by hand. After a change in `frontend/`, test and build it, and commit both folders:

```powershell
cd frontend
pnpm install
pnpm test
pnpm build
```

Releases: bump `version` in `pyproject.toml`, push, then push a tag `vX.Y.Z` that matches it. GitHub Actions runs the tests and publishes the zip. Protocol: [docs/protocol.md](docs/protocol.md). Features: [docs/features.md](docs/features.md). Rules for agents: [.agents/AGENTS.md](.agents/AGENTS.md).
