# ClaudeBridge

Run the Claude Code CLI on GPT models. ClaudeBridge is a small local server that speaks the Anthropic Messages API and forwards requests to the Codex backend with your own ChatGPT login. It also offers FreeModels routing through FreeLLMAPI and OmniRoute, or runs Claude Code on your own API key (MiniMax, DeepSeek, OpenAI or Anthropic).

```
claude  ->  bridge (127.0.0.1:29654)  ->  chatgpt.com/backend-api/codex/responses
```

Windows only. No Docker, no database. The web UI (`/web`) is served by the bridge itself.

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
2. Pick the models: **F** FreeModels Smart, **1** Codex (default), **2** Claude, **5** MiniMax API, **6** DeepSeek API, **7** OpenAI API, **8** Anthropic API.
3. Pick the conversation: Enter for a new one, `C` to continue the last one, `R` to choose from a list.

FreeModels, Codex and OpenAI API need the local bridge. Plain `claude` is unchanged. Close the bridge tab to stop the bridge.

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

## FreeModels

Open **Connections → FreeModels → Sources** to configure OmniRoute and FreeLLMAPI together. Each source keeps its own server URL and API key; either can be used on its own. **Test connection** checks the saved catalog without sending a generation request. `setup.bat` option **6**, **Connections**, edits the same saved settings. Existing keys stay encrypted for your Windows user in `%USERPROFILE%\.claude-bridge\routers.json`. The default URLs use plain HTTP on the LAN, which sends the key unencrypted: use a trusted network.

The two routers no longer appear as separate provider choices. Existing direct sessions and explicit launcher flags (`--freellmapi`, `--omniroute`) still work.

In **FreeModels → Status**, press a Smart tier or named model to open a modal with its routing strategy, qualified models in routing order and, for named models, catalog route status. FreeModels is a built-in provider that uses your existing OmniRoute and FreeLLMAPI connections. It calls eligible model IDs directly instead of using router combos. Select **FreeModels Smart** from `cli.bat` (**F**) or **FreeModels** from the web chat provider picker, then choose **Light**, **Standard**, **Heavy**, or **Extreme**. The model picker also lists named models, including current Anthropic and OpenAI entries from a maintained list. Maintained tier assignments place Gemini Neon and GPT-6.3 Astra in Extreme, GPT-6.2 Astra in Heavy, and GPT-6.2 Sol in Standard. A named choice uses only verified routes for that model across the two routers. If a tier or named model has no eligible route, it shows **(Unavailable)** and cannot be selected. FreeModels does not substitute another model for a named choice or use a paid fallback. Each choice orders its eligible routes by its own strategy, shown in its Status modal: a Smart tier is *balanced* (routes within 10% success and 1.5x first-token time of the best take turns, so one free route is not driven into its limit), and each named model is *fastest* (small and flash models), *reliable* (large reasoning models), *sticky* (keeps the last route so the upstream prompt cache stays warm) or *spread* (rotates routes with small free quotas). Routing reuses the catalog for 10 seconds instead of refetching every router per request. A route with a known first-token time gets three times that (10 to 30 s) to start before the next route is tried. A limit or connection failure before the answer starts moves the request to the next eligible route (up to eight; a Smart tier with nothing left continues into the tiers above it, a named model never changes model); once the answer streams, an error ends it without replay. Routes reporting the same upstream ID through either router honor the same cooldown; a later new request may select a healthy route from a different upstream. A FreeLLMAPI limit cools only the affected model route; OmniRoute likewise cools only the affected upstream/model route, or its quota pool if the catalog declares one. Tool continuations stay pinned to their original route. While FreeModels works, the web UI's live line and the `cli.bat` prompt band show which source and model answer (`OmniRoute · <model id>`), When a turn finishes, every source and model that answered it is listed, in the order they first answered: after **via** under the web reply, and as **Answered by** in the `cli.bat` prompt band. The bridge reports a session's current route and its answered routes at `GET /freemodels/route?session=<Claude Code session id>`. Each answered route carries its output tokens per second (averaged when it answered more than once; left out when the router sends no token count or the stream is shorter than half a second, as OpenCode's whole-part stream often is).

On every provider, while a turn runs, the web UI's live line and the `cli.bat` prompt band show the model of the last finished response and its output tokens per second (`<model> · 42 tok/s`): output tokens over the time from the first streamed piece to the end, so the wait for the first token is left out. When the turn finishes, each model's average over the turn follows the reply (web) and **Answered by** (prompt band). FreeModels shows its source and route model instead of the tier id.

Open **Connections → FreeModels → Benchmarks** in the web UI, or choose **FreeModels** in `setup.bat` (**9**). Import service CSVs to add historical observations and feed successful `status=ok`, `tools=yes` rows into Smart routing, or choose **Run ClaudeBridge benchmark** to build a plan directly from live catalogs without using generation quota. The plan reuses qualified routes, prioritizes choices that are not ready, and shows routes scheduled, deferred or blocked. It lists unavailable routes exposed by the routers' broader catalogs and marks them **Blocked by router settings**; enable a route in its service to test it. The benchmark never enables routes or calls an unavailable route. **Start benchmark** sends tests within the displayed request budget. One route can qualify for both its tier and its exact named model. By default, the benchmark queues every eligible route without a fixed request cap. The preview shows the route count and a request ceiling: two requests per route, plus up to two more for one retry. Up to four eligible routes run in parallel, while routes sharing the same router connection take turns. Rate-limited or timed-out routes move to the end of the queue and are retried once. Other available routes keep running; if only cooling routes remain, the run pauses until the earliest cooldown ends. Optional settings let you cap requests, change the timeout or select routes manually. The preview does not verify remaining quota. Runs do not survive a bridge restart.

FreeModels checks pricing in the service catalog first. For exact OpenRouter routes with no catalog price, it checks OpenRouter's public model catalog without sending router credentials or model IDs. Other upstreams with no published price in the service catalog remain unverified. Known paid routes stay excluded. You can opt into benchmarking **assumed-free** routes and separately allow passing routes in Smart with no time limit (they stop only if the route turns paid, is disabled or changes connection). Either option may incur charges; a request cap is not a spending cap.

The Routes panel can list disabled routes (display only, never benchmarked). For FreeLLMAPI, saving its dashboard login (email and password, the password protected with Windows DPAPI in `~/.claude-bridge/freellmapi-admin.json`) adds an **Enable** button on each disabled route. The web UI only; the CLI does not set or use this login.

Benchmark-only routes can include available catalog IDs without a tier and FreeLLMAPI IDs that do not prove a pinned upstream. These checks measure the exposed router ID, not a particular upstream account or model variant. Known paid routes stay excluded, and unknown prices still need explicit opt-in. Benchmark-only results never qualify a route for Smart. Smart needs a current route identity, an assigned tier, and a successful qualifying streaming tool round trip. A successful probe does not prove zero cost or assign a tier. Imported successful tool rows (`status=ok`, `tools=yes`) record an import observation and route evidence tied to the saved connection, so they can qualify their tier and exact named model (free-verified rows for up to 24 hours, assumed-free rows with no time limit); FreeLLMAPI `custom:...` CSV IDs are matched to their live flattened catalog ID through the catalog model name. Imported `free=likely`/unknown rows need the import assumed-free Smart opt-in, while known paid routes are skipped. Imported failed rows remain history only, and duplicate imports do not add duplicate observations.

## API keys

`providers.json` lists API providers: MiniMax API, DeepSeek API, OpenAI API and Anthropic API. Set the key with `setup.bat` option **6** or the web UI's Connections modal, which also sets up the routers and Codex. It is stored like a router key, and the URL must use HTTPS (plain HTTP only on localhost). **Every request on these is billed to the API account**, not to a subscription.

- **OpenAI API:** Claude Code talks to the bridge (`/openai/v1/messages`), which adds the key and calls the public Responses API. The key never enters Claude Code. Tier models must be `gpt-` ids.
- **Anthropic API:** Claude Code talks to Anthropic directly, with the key as `ANTHROPIC_API_KEY` and Claude's own models. An interactive session may ask you to approve the key; if you decline, Claude Code uses your subscription login.
- **MiniMax and DeepSeek:** Claude Code talks to their Anthropic-style endpoints directly.

## What the bridge adds

- **Provider row, model and effort controls, plan and context limits** above the prompt (mods in `mods/`).
- **Quiet view:** hides tool calls and shows the task list (`setup.bat` option 5).
- **Reasoning kept between turns** and shown as a short summary.
- **Web search** through the Codex web search.
- **Auto mode** checks made by the session's GPT model.
- **Push fix:** pushes to the current branch when you ask, instead of refusing on `main`.

Details of each: [docs/guide.md](docs/guide.md).

The web UI's **MCP servers** window switches ClaudeBridge's own MCP servers on or off. They give FreeLLMAPI and OmniRoute sessions web search, rerank, decisions, embeddings, speech, images and video through the router; all but search start off. [Details](docs/guide.md#mcp-servers)

## Safety

- The bridge listens on `127.0.0.1` only and refuses foreign `Origin` and `Host` headers.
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

Releases: bump `version` in `pyproject.toml`, push, then push a tag `vX.Y.Z` that matches it. GitHub Actions runs the tests and publishes the zip. Protocol: [docs/protocol.md](docs/protocol.md). Features: [docs/features.md](docs/features.md). Rules for agents: [AGENTS.md](AGENTS.md).
