# Forge

[Forge](https://github.com/ScutiToolServices/Forge) runs sandboxes in containers on a server. ClaudeBridge works with them in two ways, on Windows and in the server version:

- [Sessions in a sandbox](#sessions-in-a-sandbox): Claude Code and its commands run in the sandbox.
- [Shared folders](#shared-folders): Claude Code runs where ClaudeBridge runs and changes the sandbox's files.

## Sessions in a sandbox

**A sandbox you already open with `ssh forge-<name>` needs no setup.** ClaudeBridge reads `~/.ssh/config` on its computer and lists every host whose `User` is a sandbox name and whose port is 29410 or whose name starts with `forge-`. Press the folder button below the message box and choose the sandbox. It connects with the key of that entry, which must work without asking for a passphrase. Files added with `Include` are not read.

To add a sandbox without an entry there, or in the server version:

1. In the web UI, press the folder button below the message box and choose **Add a Forge sandbox**. **New session** has the same list behind the cube button beside the folder.
2. Follow the steps under **Add a sandbox**: add the shown key in Forge under **SSH keys**, then enter the server, the SSH port and the sandbox's name. The first use installs Claude Code in the sandbox. It takes up to a few minutes and about 500 MB.
3. Press the sandbox in the list, choose the model and start the session. The folder button now browses the sandbox. A chat that already has messages stays where it is: choosing a sandbox opens a new session there.

The folder of such a session is written as `forge://<sandbox>/workspace/<folder>`, which can also be the default folder in Settings.

**Models.** Codex, FreeRouter and OpenAI API go through ClaudeBridge, and their keys and logins never enter the sandbox. Claude needs its own sign-in there: run `claude /login` in the sandbox's terminal. The other API key providers are refused, because Claude Code would need their key in the sandbox.

**Safety.** While a session is open, programs in that sandbox can read the session's token and use your plan through it. The token reaches the model addresses only and ends with the session. For the sandboxes you add, ClaudeBridge has an SSH key of its own, `forge_key` in its data folder; remove it in Forge to end its access.

**Conversations.** The sandbox keeps the conversation, and ClaudeBridge keeps a copy for the history. Continuing one needs the sandbox: if you delete the sandbox, you can no longer continue its conversations.

Limits:

- Web UI only, not `cli.bat`.
- No MCP servers, skills in the slash menu, hooks or `session-guard` of this computer, and no tasks.
- A session stops when ClaudeBridge or the connection stops. The next message starts it again.
- Starting or changing the model takes a few seconds longer.

## Shared folders

Each sandbox's `/workspace` is a folder on the server, `/DATA/ForgeWorkspaces/<name>` by default. Commands still run where ClaudeBridge runs, not in the sandbox, so programs installed in the sandbox are not available.

Do not let two agents change the same folder at the same time.

### Server version

**The AI in ClaudeBridge can then read and change the files of every Forge sandbox.**

Run this once on the server. It adds the folder in a file of its own, which updates keep, and restarts ClaudeBridge, which ends running turns:

```
cd /DATA/Apps/ModelEngines/ClaudeBridge && printf 'services:\n  claudebridge:\n    volumes:\n      - /DATA/ForgeWorkspaces:/projects/forge\n' | sudo tee docker-compose.override.yml && sudo DOCKER_CONFIG=/DATA/.docker docker compose up -d
```

If you already have a `docker-compose.override.yml`, add the volume to it by hand: the command replaces the file.

The folder button now lists `forge`, with one folder per sandbox. New sandbox folders appear by themselves. Create them in Forge, not here. To undo it, delete `docker-compose.override.yml` and run the last command again.

### Windows

The server must share the folder over the network, as ZimaOS does with its disks.

1. Open `\\<server>\<share>\ForgeWorkspaces` in File Explorer and sign in if Windows asks.
2. Choose the sandbox's folder as the project folder, in the web UI or `cli.bat`.
3. For Git, trust the shared folder once (Git 2.46 or newer). In PowerShell:

   ```powershell
   git config --global --add safe.directory '%(prefix)///<server>/<share>/ForgeWorkspaces/*'
   ```

Clone repositories inside the sandbox. A repository made from Windows belongs to another user there, and Git in the sandbox refuses it.
