# Forge and other SSH servers

[Forge](https://github.com/ScutiToolServices/Forge) runs sandboxes in containers on a server. ClaudeBridge works with them in two ways, on Windows and in the server version. The first also works with any other Linux server you reach over SSH:

- [Sessions in a sandbox](#sessions-in-a-sandbox): Claude Code and its commands run in the sandbox.
- [Sessions on another server](#sessions-on-another-server): the same, on a server without Forge.
- [Shared folders](#shared-folders): Claude Code runs where ClaudeBridge runs and changes the sandbox's files.

## Sessions in a sandbox

**A sandbox you already open with `ssh forge-<name>` needs no setup.** ClaudeBridge reads `~/.ssh/config` on its computer and lists every host whose `User` is a sandbox name and whose port is 29410 or whose name starts with `forge-`. Press the folder button below the message box and choose the sandbox. It connects with the key of that entry, which must work without asking for a passphrase. Files added with `Include` are not read.

To add a sandbox without an entry there, or in the server version:

1. In the web UI, press the folder button below the message box and choose **SSH connections**. The same list is in the ClaudeBridge menu, and in **New session** behind the cube button beside the folder.
2. Press **Add a connection** and keep **Forge sandbox**. Add the shown key in Forge under **SSH keys**, then enter the sandbox's name, the server and the SSH port. The connection is tested when you press **Add**. The first use installs Claude Code in the sandbox. It takes up to a few minutes and about 500 MB.
3. Press the sandbox in the list, choose the model and start the session. The folder button now browses the sandbox. A chat that already has messages stays where it is: choosing a sandbox opens a new session there.

The folder of such a session is written as `forge://<sandbox>/workspace/<folder>`, which can also be the default folder in Settings.

**Models.** Codex, FreeRouter and OpenAI API go through ClaudeBridge, and their keys and logins never enter the sandbox. Claude needs its own sign-in there: run `claude /login` in the sandbox's terminal. The other API key providers are refused, because Claude Code would need their key in the sandbox.

**Safety.** While a session is open, programs in that sandbox can read the session's token and use your plan through it. The token reaches the model addresses only and ends with the session. For the sandboxes you add, ClaudeBridge has an SSH key of its own, `forge_key` in its data folder; remove it in Forge to end its access.

**Conversations.** The sandbox keeps the conversation, and ClaudeBridge keeps a copy for the history. Continuing one needs the sandbox: if you delete the sandbox, you can no longer continue its conversations.

The gear beside a connection opens its settings:

- **Test connection** only connects and says which Claude Code is there.
- **Set up** installs Claude Code, or updates it to the version ClaudeBridge uses.
- **Forget server identity** is for a server you installed again. ClaudeBridge refuses a server whose SSH identity changed until you press it. Do not press it when you do not know why the identity changed.
- **Remove** takes the connection off the list. Its chats go on when you add it again with the same name.

Limits:

- Web UI only, not `cli.bat`.
- No MCP servers, skills in the slash menu, hooks or `session-guard` of this computer, and no tasks.
- A session stops when ClaudeBridge or the connection stops. The next message starts it again.
- Starting or changing the model takes a few seconds longer.

## Sessions on another server

In **Add a connection**, choose **Other server** and enter a name, the server, its SSH port, your user there and the project folder. Sessions start in that folder and can choose the folders inside it. It must be a whole path such as `/home/me/projects`, and not a link.

Add the shown key as a line of `~/.ssh/authorized_keys` of that user. If you already open the server with `ssh <name>`, choose that name under **Connect with** instead: ClaudeBridge then uses the server, user and key of your SSH config.

The server needs Linux with Python 3.9, Node.js 18 and npm, all found by a command run over SSH. Claude Code is installed in `~/.claude-bridge` there.

**There is no sandbox around such a session.** Claude works with all rights of that user, on the whole server. Everything else is as in a sandbox, and the address of the folder has the same form: `forge://<name>/workspace/<folder>`, where `/workspace` stands for the project folder.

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
