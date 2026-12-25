"""Starts agent.py in a Forge sandbox over SSH and talks to it in frames."""
from __future__ import annotations

import asyncio
import base64
import json
import shutil
import zlib
from collections.abc import Awaitable, Callable
from functools import lru_cache
from pathlib import Path

from src.errors import BridgeError
from src.ui.child_process import NO_WINDOW, kill
from src.ui.sandbox import forge_settings, ssh_config
from src.ui.sandbox.frames import ANSWER, ERROR, START, pack, read_frame, split
from src.ui.sandbox.place import Place

Transport = Callable[[Place, str], Awaitable[asyncio.subprocess.Process]]
_HERE = Path(__file__)


@lru_cache(maxsize=1)
def agent_command() -> str:
    """Blocking the first time. No double quotes: Windows would have to escape them."""
    source = (_HERE.parents[1] / "project.py").read_bytes() + b"\n" + _HERE.with_name("agent.py").read_bytes()
    code = base64.b64encode(zlib.compress(source, 9)).decode("ascii")
    return ("exec python3 -u -c 'import base64,sys,zlib;exec(zlib.decompress(base64.b64decode(sys.argv[1])))' " + code)


def _ssh_arguments(place: Place) -> list[str]:
    program, settings = shutil.which("ssh"), forge_settings.load()
    if program is None:
        raise BridgeError(503, "The OpenSSH client is not installed on this computer.")
    if place.sandbox not in settings["sandboxes"]:
        if alias := ssh_config.detected().get(place.sandbox):
            return _own_config_arguments(program, alias)
        raise BridgeError(409, f"The Forge sandbox {place.sandbox} is not added here. Add it under Forge sandboxes.")
    forge_settings.public_key()
    options = {"BatchMode": "yes", "ConnectTimeout": "10", "ServerAliveInterval": "15", "ServerAliveCountMax": "3",
               "IdentitiesOnly": "yes", "IdentityAgent": "none", "StrictHostKeyChecking": "accept-new",
               "UserKnownHostsFile": f'"{forge_settings.known_hosts_path().as_posix()}"', "LogLevel": "ERROR"}
    return [program, "-T", "-F", "none", "-i", str(forge_settings.key_path()),
            *(part for name, value in options.items() for part in ("-o", f"{name}={value}")),
            "-p", str(settings["port"]), "-l", place.sandbox, settings["host"]]


def _own_config_arguments(program: str, alias: str) -> list[str]:
    """The person's own entry and key, without lending the sandbox their agent or their forwards."""
    options = {"BatchMode": "yes", "ConnectTimeout": "10", "ServerAliveInterval": "15", "ServerAliveCountMax": "3",
               "StrictHostKeyChecking": "accept-new", "ClearAllForwardings": "yes", "ForwardAgent": "no",
               "ForwardX11": "no", "RemoteCommand": "none", "LogLevel": "ERROR"}
    return [program, "-T", *(part for name, value in options.items() for part in ("-o", f"{name}={value}")), alias]


async def ssh(place: Place, command: str) -> asyncio.subprocess.Process:
    arguments = await asyncio.to_thread(_ssh_arguments, place)
    return await asyncio.create_subprocess_exec(
        *arguments, command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=NO_WINDOW)


transport: Transport = ssh


def _own_alias(place: Place) -> str | None:
    """Blocking."""
    return None if place.sandbox in forge_settings.load()["sandboxes"] else ssh_config.detected().get(place.sandbox)


def _failure(place: Place, said: str, alias: str | None = None) -> BridgeError:
    """What to do about a connection that never reached the agent."""
    text = said.lower()
    if "identification has changed" in text or "host key verification failed" in text:
        remedy = (f"run ssh {alias} in a terminal and follow what it says" if alias
                  else f"delete {forge_settings.known_hosts_path()} and try again")
        message = f"The server's SSH identity changed. If you reinstalled Forge, {remedy}."
    elif "permission denied" in text and alias:
        message = (f"Forge refused the key of {alias} in your SSH config, or the key has a passphrase. "
                   f"Check that ssh {alias} connects without asking for anything.")
    elif "permission denied" in text:
        message = f"Forge refused the key. In Forge, open SSH keys, add ClaudeBridge's key and allow the sandbox {place.sandbox}."
    elif any(sign in text for sign in ("refused", "timed out", "could not resolve", "unreachable", "no route")):
        message = "Forge does not answer. Check the server address and port, and that Forge is running."
    elif "python3" in text and "not found" in text:
        message = "This sandbox has no python3, which ClaudeBridge needs there."
    else:
        message = f"The connection to the sandbox {place.sandbox} ended. Check that it still exists in Forge."
    return BridgeError(502, message)


async def open_agent(place: Place, start: dict, wait: float = 40) -> tuple[asyncio.subprocess.Process, dict, bytes]:
    """The running connection and the agent's first answer. BridgeError with a message for the person when it fails."""
    process = await transport(place, await asyncio.to_thread(agent_command))
    try:
        async with asyncio.timeout(wait):
            try:
                process.stdin.write(pack(START, json.dumps({**start, "path": place.path}).encode()))
                await process.stdin.drain()
                frame = await read_frame(process.stdout)
            except (OSError, ValueError):
                frame = None
            if frame is None:
                said = (await process.stderr.read(4096)).decode("utf-8", "replace")
                raise _failure(place, said, await asyncio.to_thread(_own_alias, place))
        kind, _, payload = frame
        if kind == ERROR:
            raise BridgeError(409, payload.decode("utf-8", "replace")[:500])
        if kind != ANSWER:
            raise BridgeError(502, "Unexpected answer from the sandbox.")
        try:
            return (process, *split(payload))
        except ValueError:
            raise BridgeError(502, "Unexpected answer from the sandbox.") from None
    except TimeoutError:
        kill(process)
        raise BridgeError(504, f"The sandbox {place.sandbox} did not answer in time.") from None
    except BaseException:
        kill(process)
        raise


async def ask(place: Place, op: str, *, wait: float = 40, **fields) -> tuple[dict, bytes]:
    """One question on a connection of its own."""
    process, answer, data = await open_agent(place, {"op": op, **fields}, wait)
    kill(process)
    await process.wait()
    return answer, data
