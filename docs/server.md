# Server version

ClaudeBridge in a Docker container on a Linux server, opened from any device on your network. The Windows version stays as it is; the two share no chats.

**Whoever knows the password can run commands in the container and spend your plans.** The page uses plain HTTP: keep it inside your home network, and put it behind HTTPS (a tunnel or a reverse proxy) before you open it to the internet.

## Install and update

1. On the PC, in the project folder, pack the program:

   ```
   tar -czf claudebridge.tgz --exclude=__pycache__ Dockerfile .dockerignore docker-compose.yml pyproject.toml uv.lock providers.json models.default.json claude-models.default.json src mods/session-guard web
   ```

2. Only for the first install, to move the PC's API keys and settings: `uv run python -m tools.server_data data.tgz`. Whoever has this file has the keys. Delete it on both computers after the install.
3. Copy the packages and `server/install.sh` to a private folder on the server. There, run `sudo bash install.sh claudebridge.tgz data.tgz` (without `data.tgz` for an update). Keys saved on the server are never replaced.
4. Open `http://<server>:29654`, enter the setup code the script printed and choose a password.
5. Sign in to the providers you use, in a terminal on the server:

   ```
   sudo docker exec -it claudebridge codex login --device-auth
   sudo docker exec -it claudebridge claude /login
   ```

FreeRouter and the API key providers need no sign-in there, only their key under Connections.

## Where things are

Everything is in `/DATA/Apps/ModelEngines/ClaudeBridge`; `sudo ROOT=/other/folder bash install.sh ...` changes it.

- `projects/`: the only project folder the AI sees, as `/projects` in the container. Create or clone projects there.
- `projects/forge/`: only when you add it, the folders of your Forge sandboxes. See [Forge](forge.md).
- `data/`: keys, logins, chats and settings. API keys are encrypted with `data/home/.claude-bridge/secret.key`: back both up together. The AI's commands run as the same user as the bridge, so they can read this folder.

Port, bind address and memory limit are `SERVICE_PORT`, `SERVICE_BIND` and `MEMORY` in a `.env` beside `docker-compose.yml`. `ROUTER_HOST` is the name under which FreeRouter runs on the same server.

## Differences from the Windows version

- The folder button lists the folders in `projects/` and can make a new one.
- Restart works; stop and update do not. Update by installing again.
- A deleted chat goes to `data/home/.claude-bridge/trash`.
- Only the web UI: no `cli.bat`, no tray icon.

- Over plain HTTP the browser allows no desktop notifications (a beep and the tab title tell you instead), and Paste in the right-click menu only says to press Ctrl+V.

## Password and sign-out

Both are in the ClaudeBridge menu at the bottom of the side panel. A sign-in lasts 30 days. **Change password** also signs out every other device: use it when you lose one.

## Forgotten password

Delete `data/home/.claude-bridge/server-access.json` and restart the container. The log has a new setup code: `sudo docker logs claudebridge`.
