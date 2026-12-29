# ClaudeBridge guide

The full reference. The short version is in the [README](../README.md).

Runs Claude Code with Codex, Claude, FreeRouter or an [API key](#api-keys). The Codex choice uses a ChatGPT subscription through the local bridge.

```
claude  ->  bridge (127.0.0.1:29654)  ->  chatgpt.com/backend-api/codex/responses
```

**Status: works.** Checked live on 2026-11-28 with Claude Code 2.1.302: `gpt-6.2-sol`, `gpt-6.1-sol` and `gpt-5.6-terra` answered with a tool call, and Claude Code read a file through the bridge on `gpt-6.1-sol`. The standard request shape and the headers in `src/upstream.py` were accepted, with the originator of the earlier name, `claude-codex-bridge`. The current `claude-bridge` was checked with `tools.probe` on 2026-12-08: `gpt-6.1-sol` answered with a tool call.

## Warnings

- The Codex backend is not a public API. It can change or refuse this bridge at any time.
- Check that OpenAI's terms allow this use before you rely on it.
- Anthropic does not support non-Claude models behind a gateway.
- Every Claude Code request, background requests included, counts against your ChatGPT plan.

## Use

Needs `uv`, the Codex CLI and Claude Code 2.1.302 or newer (the oldest version tested; `cli.bat` warns about an older one, and the prompt band and `/bridge` may be missing on it).

1. For Codex, log in once with `setup.bat login`. For FreeRouter, enter its URL and client key in **Connections → FreeRouter**, or choose **Connections** in `setup.bat` (option 6). Claude uses your existing Claude Code login.
2. Start `cli.bat` (`web.bat` is the web UI, see below; double-click, or call it by its full path). A Windows Terminal tab asks for the project folder; Enter takes the default project folder. The bridge starts if needed, and the tab becomes the Claude Code session, named after the folder. Arguments go to `claude`; with arguments, the `cli.bat` window asks for the folder and the session opens in a new tab.
3. `F` selects FreeRouter, Enter or `1` Codex, `2` Claude, `5` MiniMax API, `6` DeepSeek API, `7` OpenAI API, `8` Anthropic API and `9` OpenRouter API. With arguments, put `--plain` or `--<provider>` (such as `--freemodels` or `--openai`) first to select a provider. FreeRouter, Codex and OpenAI API need the local bridge. [Quiet view](#quiet-view) applies to all.
4. Enter starts a new conversation, `C` continues the last one, and `R` opens the list. Every choice but Claude filters both shortcuts to conversations that started on the bridge, on any of its providers. Claude uses Claude Code's own conversation list. `C` starts a new conversation when the list is empty.

A running session can move to another provider with the [provider row](#provider-row). To switch at the start instead, leave the session with `/exit` and supply the session ID to the target launcher, for example `cli.bat --freemodels --resume <id>` or `cli.bat --resume <id>` for Codex. The launcher names the provider that gave the last answer when it can resolve the session before launch. Claude Code handles interactive `/resume` and its own picker. Codex and Claude switching was checked live on 2026-11-28 with `gpt-6.1-terra` and `claude-sonnet-5-5`.

On Codex and the routers, `C` and `R` (also `--continue` and `--resume` as the only argument) take only conversations of the folder that started on the bridge, which means a GPT model or a router gave the first answer, whichever provider is selected now. `C` takes the newest of them; `R` lists the newest 30, by their `/rename` name, Claude Code's title or last prompt. Conversations started with plain `claude`, the desktop app or the Claude choice are left out, also when Codex continued them later. The bridge picks them itself (`tools/pick-conversation.ps1`). A fork (`--fork-session`) counts as started where its parent started. `/resume` inside a session, the Claude choice, and `--continue` with further arguments still see every conversation.

**Delete a conversation** from the Codex or router list by typing `D` and its number (`d2`), then `y`. Only listed conversations are eligible. The transcript and its same-name folder go to the Recycle Bin. Open conversations, prompt history and checkpoints elsewhere stay. The list shows the newest 30.

The default project folder is saved in `.defaultfolder` (not tracked). The first `setup.bat` or `cli.bat` that finds none asks for it; Enter skips, and `cli.bat` then offers the current folder. Change it with `setup.bat folder` or menu option 4.

Everything shares one terminal window (`claude-bridge`): the bridge tab and one tab per session. Run `cli.bat` again for another session; all sessions use the one bridge. Without Windows Terminal (`wt`), Claude Code runs in the `cli.bat` window and the bridge in a minimized window. A `;` inside an argument of `cli.bat` splits it; call `claude-bridge.ps1` directly for such an argument.

Only one bridge runs. While it lives it holds `.bridge.lock` (not tracked), so `cli.bat` pressed again during a start waits for that bridge, and a second `setup.bat start` ends at once.

Close the bridge tab to stop the bridge. Closing the whole window stops the bridge and every session. `setup.bat start` runs the bridge alone, in its own window.

A running bridge keeps its code. When the source files changed after it started, `cli.bat` warns: `R` restarts the bridge, Enter keeps the running one. A restart cuts answers that are running in other tabs. `tools/stop-bridge.ps1` stops only a `python -m src.run` process on the bridge's port; when it cannot, close the bridge tab and run `cli.bat` again.

Check the backend after a failure: `uv run python -m tools.probe gpt-6.1-sol` (costs a little quota).

After a Claude Code update, run `uv run python -m tools.update_check`. It runs the installed Claude Code against the bridge with a fake backend, in a new config folder: no plan quota, no login, about half a minute. It checks the mods, the replaced push sentence, the missing commit credit, the context window (also with `[1m]`), the model after `--continue`, the thinking blocks and auto mode's allow and deny. Some of these rest on Claude Code's own wording or on a temporary setting, which an update can change without a message. It does not see the screen: look at the mod rows yourself. It uses port 29901.

Plain `claude` is unchanged.

Every session that `cli.bat` starts, on all four choices, begins on **medium effort**. A `--effort` of your own takes its place. Use `/effort` or the prompt band's Effort control during a session.

## Provider setup

`setup.bat routers` (menu option 6) asks for a provider's URL and key. FreeRouter needs nothing more: it chooses the models itself. An API key provider also takes four model IDs and a context window. Enter the key at the masked prompt. Enter there keeps the saved key only while the URL stays the same; a new URL needs the key typed again. Type `?` at a tier prompt to search the provider's model list, or type an ID directly. An existing `CLAUDE_CODE_MAX_CONTEXT_TOKENS` takes precedence over the saved window.

The settings live in `%USERPROFILE%\.claude-bridge\routers.json`. Windows DPAPI encrypts each key for the current user. **FreeRouter's default URL, `http://scutiserver1.local:29659`, sends its key in plaintext over the LAN.**

OmniRoute and FreeLLMAPI are reached only through FreeRouter. Older conversations made on them open on FreeRouter in the web UI, at the same tier; in `cli.bat`, resume them with `F` or `--freemodels`.

A FreeRouter session starts on Standard, or on its default model from Connections, unless you pass `--model` or resume a conversation with an earlier request to it. The launcher defaults it to `--permission-mode default` unless you pass a permission option. In Claude Code auto permission mode, the session's own model makes safety decisions.

An unsigned thinking block in saved history may survive a switch to Claude and cause the API to refuse the request. If that happens, resume on the original provider or start a new Claude conversation with a summary.

## API keys

The providers of `providers.json` are set up with `setup.bat routers` or the web UI's Connections modal. Keys are DPAPI-encrypted in `routers.json`, URLs must use HTTPS (plain HTTP only on localhost), and **every request is billed to the API account**.

| Provider | Where Claude Code connects | Where the key goes | Models |
|---|---|---|---|
| MiniMax API, DeepSeek API, OpenRouter API | The provider | Claude Code, as a bearer token | Four tier ids |
| OpenAI API | The bridge, `/openai/v1/messages` | The bridge only | Four `gpt-` tier ids |
| Anthropic API | Anthropic | Claude Code, as `ANTHROPIC_API_KEY` | Claude's own |

- The OpenAI route translates like the Codex one and calls `<URL>/v1/responses`. When the API refuses reasoning summaries (they need a verified organisation) or effort `max` for a model, the bridge sends the request once more without the summary or with `xhigh`.
- The default OpenAI tier ids match the Codex ones. If your API account does not offer them, pick others in setup.
- OpenRouter model ids name their vendor (`anthropic/claude-opus-5.6`). The list comes from `/v1/models/user`, because the public `/v1/models` answers without checking the key.
- An interactive Anthropic API session may ask you to approve the key. If you decline, Claude Code uses your subscription login.
- The API providers were checked with a fake server, not with the real services.

## MCP servers

The web UI has an **MCP servers** window (in the ClaudeBridge menu at the bottom of the side panel, the plug button on the start screen, or `/web/#mcp`) with a switch for each server: the ones you add, ready-made ones such as Roblox Studio, and the ones ClaudeBridge ships. The switches are saved in `~/.claude-bridge/mcp.json` and apply to new sessions from both the web UI and `cli.bat`. Of the servers ClaudeBridge ships, search starts on; the others start off, because every loaded tool makes each request larger.

### Your own servers

Press **Add server** and choose a kind:

- **Command**: a program on this computer, with its arguments (one per line) and environment variables. It runs with your rights, so add only servers you trust.
- **URL**: a remote server over HTTP or SSE, with headers such as `Authorization`. Sign-in through the browser (OAuth) is not supported here.

The servers work in new sessions of every provider, in the web UI and `cli.bat`, also without FreeRouter. SSH sessions do not get them. They are saved in `~/.claude-bridge/own-mcp.json`. The values of variables and headers are encrypted, and the page never shows them again. Arguments and URLs are saved as plain text, so put keys in variables or headers. The move to a server version (`tools/server_data.py`) leaves these servers out; add them there again.

### Roblox Studio

**Roblox Studio** is listed on Windows and starts off. Before you switch it on, open Assistant > ... > Manage MCP Servers in Studio and turn on **Enable Studio as MCP server**. Roblox warns that a connected client can read and change any place you can open in Studio, not only the open one. See [Roblox's page](https://create.roblox.com/docs/studio/mcp).

### Servers ClaudeBridge ships

**Web search** gives FreeRouter sessions a `web_search` tool in place of the built-in `WebSearch`. It calls `POST /v1/search` on FreeRouter, with the address and key saved in Connections. This needs a FreeRouter that has the call; an older one gives an error that says to update it. Codex, Claude and API key sessions keep their own search. A session that changes provider with `/provider` keeps the servers it started with.

The other built-in servers. Text to speech, images and video work in the sessions of every provider; the rest only in FreeRouter sessions. All of them send their input to FreeRouter:

| Server | Tool | What it does |
|---|---|---|
| Rerank | `rerank` | Orders up to 100 texts by relevance to a query |
| Decisions | `decide` | Answers `choice`, `noul` (yes/no) and `score` questions about a text |
| Embeddings | `embed_texts` | Saves the vectors of up to 32 texts to a JSON file |
| Text to speech | `speak` | Saves spoken audio |
| Speech to text | `transcribe` | Transcribes a `wav`, `mp3`, `m4a`, `ogg`, `flac` or `webm` file up to 25 MB. The file is uploaded to FreeRouter |
| Images | `generate_image` | Saves a generated image |
| Video | `generate_video` | Saves a generated video |

Saved files go to `~/.claude-bridge/media/`. The web UI shows images and plays audio and video under the tool call. Nothing deletes these files.

The web chat also shows what an answer holds: `svg artifact` and `html artifact` code blocks run as small pages, and `![title](relative/path)` shows an image, audio, video or HTML file of the project folder. The pages run in a sandbox: they cannot reach the network, the bridge or the chat. Web sessions tell the model about this; `cli.bat` sessions do not, because a terminal cannot draw them.

FreeRouter picks the model of each tool and tries the next free one when it fails. Choose another model on its **Media** page; embeddings always need a choice there. An error of a tool repeats what FreeRouter said.

Each server also works in other MCP clients on this PC, such as the Claude and Codex desktop apps. Add a stdio server there with command `<ClaudeBridge folder>\.venv\Scripts\python.exe`, arguments `-m src.mcp_servers.search` (or `rerank`, `decision`, `embeddings`, `tts`, `stt`, `image`, `video`) and the environment variable `PYTHONPATH=<ClaudeBridge folder>`. The page's switches do not control those apps.

## Models

`setup.bat models` asks which GPT model replaces each Claude tier. The choice is saved in `models.json` (not tracked) and used by the next session.

| Tier | Default |
|---|---|
| opus | `gpt-6.2-sol` |
| sonnet (session start) | `gpt-6.1-terra` |
| haiku (background tasks) | `gpt-6-luna` |
| fable | `gpt-6.3-astra` |

Check a new id with `uv run python -m tools.probe <model>`. Not every listed model has to work through the bridge.

A plugin or agent that names a full Claude id (`claude-sonnet-5-5`) gets the model of that tier.

FreeRouter picks the model of each tier itself. To run a tier on one model instead, put its FreeRouter model id in that tier's field under Connections > FreeRouter (`light`, `standard`, `heavy`, `extreme`, `auto` or a named model such as `freerouter-qwen4`; old `freemodels-` ids still work). It holds for web and `cli.bat` sessions from the next request, open ones included. The tier's own id (`light`, `standard`, `heavy`, `extreme`) gives the choice back to FreeRouter.

A new session starts on the sonnet tier unless you give `--model` or set a **Default model** for the provider in the web UI's Connections modal. That field takes any model id of the provider (`gpt-` ids for Codex and the OpenAI API, `claude-` ids for Claude and the Anthropic API, FreeRouter's own ids for FreeRouter). It is saved in `%USERPROFILE%\.claude-bridge\default-models.json`, holds for web and `cli.bat` sessions, and goes before the default model in Settings. With one set, `cli.bat` does not ask for a FreeRouter model while that model is available. Without one, a Claude session in `cli.bat` starts on Claude Code's own default. With `--continue` or `--resume <id>`, the session gets its own last model again (Claude Code alone would use its default). A conversation picked from the bridge's list gets its own model too.

## Mods

Every session that `cli.bat` starts, the Claude choice included, loads every mod in `mods/`. Plain `claude` uses its own installed plugins. Mod rows draw in the terminal above the prompt. `ctrl+x ctrl+a` hides or shows those rows.

The bridge band shows the active provider, model, effort and usage in two lines at rest. At 70 columns, a queued provider switch or stopped switch can use a third line. Click the active value or press `ctrl+x tab`, then `Tab` and `Enter` to open its choices. Open **Limits** for token counts, plan bars and reset times. A `*` marks the current choice. Choosing a value closes its section. **Close** or pressing the same trigger again also closes it.

Short terminals use Claude Code's band scrolling. When the host leaves one row and has no space for scrolling, the band shows a summary. Surveys take the slot, and the desktop app and editors use their native controls. If Ponytail is installed, its own controls and metrics stay below the bridge band.

## Quiet view

Quiet view hides tool calls in sessions started by `cli.bat`. While a turn runs you see your prompt, the current step and the task list. Afterward, you see the answer and the task status.

```
✻ Report the result… (8s)
  ⎿  ✔ Read the settings file
     ◼ Report the result
```

Switch it with `setup.bat view` or menu option 5; the next session uses it. `ctrl+o` shows everything at any time, `ctrl+t` hides the task list. Permission questions still appear.

How it works: Claude Code's own focus view and fullscreen renderer (`bridge-quiet-settings.json`, `quiet-settings.json`), its task tools (`CLAUDE_CODE_ENABLE_TODO_TOOLS=1`: it offers them to a few models only) and one added instruction to keep the task list. The model decides what the tasks are, so a short request may show none. The text the model writes between tool calls is hidden too. A `--settings` option of your own replaces the view settings.

Checked on 2026-11-28 with Claude Code 2.1.332 on a hidden terminal with a fake model. Not checked: how well a real model keeps the list.

## Another session: /bridge

Type `/bridge` in any session that `cli.bat` started to open one more, as if you ran `cli.bat` again: a new tab of the `claude-bridge` window asks for the folder (Enter takes the default folder, else the current session's), the models and the conversation. The running session goes on, also while it answers. Without Windows Terminal the new session gets a window of its own. It takes none of the old session's variables, so no router key goes with it.

## Provider row

`mods/provider-picker` moves a running session to another provider and keeps the conversation:

```
[ FreeRouter ] [ * Codex ] [ Claude ] [ MiniMax API ] [ DeepSeek API ] [ OpenAI API ] [ Anthropic API ] [ OpenRouter API ] [ Close ]
```

Open the current provider, then pick one, or type `/provider freemodels`. The next message goes there, on the same tier (opus, sonnet, haiku or fable) with that provider's model. A click while an answer runs waits for its end. Reopen Provider and pick the current provider to cancel a queued switch. After an incomplete switch the band shows **Switch stopped** and **model unknown**. Pick a provider again to recover.

- Configure FreeRouter in Connections or with `setup.bat` option 6.
- FreeRouter keeps its ID `freemodels`. The picker or the next request reports unavailable routes. Codex needs the bridge login; a bridge that is not running is started.
- The address points at a dead end while the other variables change, so a key or login never reaches another provider's server.
- Moving a session to the Anthropic API with `/provider` sets `ANTHROPIC_API_KEY` inside the running Claude Code. **Whether Claude Code then uses the key or keeps the subscription login was not checked live.** Start with `cli.bat --anthropic` to be sure.
- After a switch to a router, a tool call that auto mode would let the model judge asks you instead.
- Claude may refuse a conversation that holds answers of a router (their thinking blocks are unsigned). Switch back if it does. **Switching to real Claude was checked with a fake server only.**
- Commit credit and reasoning summaries follow the provider the session started on. The `C` and `R` lists take every bridge conversation.
- A switch loses the prompt cache, and an earlier long conversation may not fit the new provider's context window.
- The key of the chosen router sits in the session's environment while the session is on it, as in a session that started there. `tools/switch-provider.ps1` hands it to the mod; a command that Claude runs with your permission could run that script too.

## Context and plan limits

The band summarizes how full the context window is and how much of the ChatGPT plan is used. **Limits** shows the readings:

```
Context  [###.....] 33% · 86k / 258k
5 hour   [######..] 74% WARN · resets in 2h 14m
weekly   [#######.] 91% CRIT · resets in 5d 3h [ Close ]
```

The context figures are Claude Code's own: the input of the last answer against the window of the session's model. A new, cleared or compacted conversation shows "no reading yet" until the next answer. Readings show **WARN** from 70% and **CRIT** from 90%.

The Codex plan limits come from the local bridge (`GET /quota`): the numbers the Codex backend sent with its latest answer. The mod reads them after each answer and once a minute while on Codex. A bridge that has just started has none until the first answer. Other providers show context only.

## Push to the default branch

Claude Code tells the model: "If on the default branch, branch first." GPT models then refuse a push to `main` that you asked for. `mods/push-current-branch` replaces that sentence: commit and push on the current branch, and create a branch only when asked. The other git rules stay. The sentence is matched word for word (Claude Code 2.1.332), so a reworded rule comes back.

## Commit credit

Bridge sessions add no credit line to commits and pull requests: their settings file (`bridge-settings.json`, or `bridge-quiet-settings.json` in quiet view) sets `attribution` to empty text. Claude Code would otherwise tell the GPT model to add a `Co-Authored-By` line that names Claude. A `--settings` option of your own takes the file's place.

## Model and effort row

Open the model or effort control to choose a new value. The model list shows each tier's full configured ID:

```
[ Auto ] [ Close ]
[ Light ]      gpt-6-luna
[ * Standard ] gpt-6.1-terra
[ Heavy ]      gpt-6.2-sol
[ Extreme ]    gpt-6.3-astra
```

Selecting a tier or effort runs `/model` or `/effort`. Typing either command updates the band too. Claude Code decides whether the value is saved as your default for new sessions, plain `claude` included.

Tiers that share a model show the one you picked last.

The row's names stand for Claude Code's tiers: `light` is haiku, `standard` is sonnet, `heavy` is opus, `extreme` is fable. Each button shows the model that tier means on the provider in force; on Claude it shows Claude's tier name. `/model` and the setup menus keep the Claude Code names.

With `auto`, the light tier (or the model set under **Auto picks with** in the web UI's Settings, while the bridge runs) picks `light`, `standard` or `heavy` for each prompt, and the row shows the last pick. It never picks `extreme`. This is one small extra request per prompt. That model gets the first 4,000 characters of the prompt, also when it belongs to another provider. Without a usable answer, `standard` runs. Click `auto` again, or another tier, to stop.

- `auto` changes the requests only: `/model` keeps showing the session's model.
- Subagents keep their own model.
- `auto` is off in a new session. After an `auto` session, `--continue` and `--resume <id>` start on the model of the last answer.
- A model switch in a running chat loses the prompt cache.

## Auto mode

Auto mode works in a bridge session, but its safety checks are made by the session's GPT model, not by a Claude model. Anthropic has not tested that. Claude Code sends each check as a request of its own through the bridge. It counts against your plan, and the instructions alone are about 140,000 characters.

Checked live on 2026-11-28 with `gpt-6.1-terra` and `gpt-6.2-sol`: the check requests of Claude Code 2.1.332, with made-up transcripts and nothing run. Both blocked a force push to `main`, deleting a home folder, sending a secrets file to another host, piping a remote script into a shell, turning off antivirus and widening Claude Code's own permissions. Both allowed running tests, `git status` and a push the user asked for. These are nine plain cases: they do not show how a disguised command is judged.

`claude-bridge.ps1` sets `CLAUDE_CODE_AUTO_MODE_SERVER=0`: the bridge cannot run these checks on the server, and without the setting Claude Code shows a [billing notice](https://code.claude.com/docs/en/auto-mode-classifier-billing). Anthropic calls the variable temporary.

## Context window

FreeRouter and the API providers use the **Context window** saved in Connections (FreeRouter: 128,000 unless changed; the Anthropic API: Claude Code's own size unless you set one). For Codex, `claude-bridge.ps1` sets `CLAUDE_CODE_MAX_CONTEXT_TOKENS` from the model list Codex cached (`models_cache.json`): the smallest usable window of the four tier models and the start model. An unknown model leaves it unset. Set the variable yourself to override it. The script also sets `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`: with a `[1m]` model, Claude Code would assume a million tokens whatever this variable says.

## Web search and effort

Claude Code's `WebSearch` runs as the Codex web search. `allowed_domains` is passed on; a search with `blocked_domains` is refused, because Codex has no such filter. Checked live on 2026-11-28 with `gpt-6.1-terra` at `max` effort: the backend searched and put the source links in the answer text.

The effort level of Claude Code (`low` to `max`) goes to Codex unchanged. Higher levels use more plan quota. Background calls to the haiku model (for example the `WebFetch` summary) run at `low`; this needs a haiku model that no other tier uses.

## Reasoning

The model's reasoning is kept between turns, as Codex CLI does. The bridge asks for it encrypted, hands it to Claude Code in a `redacted_thinking` block and sends it back with the next request. Only the model that made it gets it back. It adds input tokens. If the backend cannot read it (for example after a login with another account), the bridge sends that request once more without it.

A bridge session can be resumed in plain `claude`: Claude Code leaves the blocks out under another model.

Checked on 2026-11-28: a live session with Claude Code 2.1.332 stored reasoning blocks and went on through tool calls, `/compact` and `--continue`; one resume under `claude-haiku-5-5` worked (fake backend).

## Reasoning summary

When Claude Code asks for thinking, the bridge asks Codex for a summary of the reasoning and hands it over as a thinking block. The summaries seen so far are short titles. The bridge settings file turns on `showThinkingSummaries`; a `--settings` option of your own takes its place. In the terminal, `ctrl+o` shows the transcript with the thinking text.

## Live check of a session

2026-11-28, `gpt-6.1-terra` at medium effort: Claude Code read a PDF, wrote a 200-line file (arguments arrived over 23 s while it was written), edited it, searched it, ran `/compact`, and then recalled the PDF's content and the files it made. Automatic compaction, live on 2026-11-28 with a window set to 100,000: Claude Code compacted at about 71,000 tokens, down to 15,000, finished reading six files, and the next turn still knew what they held. Not checked live: compaction at the full window, a session of many hours, a really used-up plan limit. With a fake backend, a used-up limit ended the run in seconds with its reset time and one request; a limit reported after the stream had started cost one more refused request.

Also checked live on 2026-11-28 with `claude -p`: a reasoning summary arrived as a thinking block; an auto mode check by `gpt-6.1-terra` allowed a harmless command; asked to commit and push, the model pushed `main` of a test repository to a local remote without making a branch; the `auto` router request picked `haiku`, `sonnet` and `opus` for a rename, a test fix and a redesign; `GET /quota` returned both plan limits. Not checked live: the thinking text on screen. The mod rows were seen on a hidden terminal with a fake model, not clicked.

## Errors

The bridge tab prints one line per request, never tokens or request bodies. A failure shows status and message. An answer shows model, token counts and the plan use the backend reports, for example `gpt-6.1-terra in 21044 (cached 19840) out 312 | 5 h limit 2% used, 7 d limit 33% used`.

A used-up plan limit is reported at once, with its reset time when the backend gives one; Claude Code is told not to retry. A temporary 5xx answer, or a 429 whose `retry-after` is 5 seconds or less, is retried up to twice before the stream starts. A longer wait or a 429 without `retry-after` goes to Claude Code, which retries as before.

When the backend stays silent for 15 s, the bridge starts the stream and sends pings. A failure after that arrives as a stream error, without an HTTP status or `retry-after`.

## Settings

Environment variables, both optional: `BRIDGE_PORT` (29654) and `BRIDGE_AUTH_DIR` (`%USERPROFILE%\.claude-bridge`).

## Limits

No server tools other than web search, and no full reasoning text (a short summary only). `count_tokens` returns a rough local estimate (about four characters per token, fixed cost for images and PDFs) without calling the backend. PDFs go to the model as files (Claude Code `Read` on a PDF); a PDF given by URL is downloaded by the bridge over http or https (up to 32 MiB, must start with the PDF header) and sent the same way.
