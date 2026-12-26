"""Starts agent.py in a Forge sandbox or on another server over SSH and talks to it in frames."""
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
from src.ui.sandbox.forge_settings import Connection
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


def _entry(name: str) -> Connection | None:
    """A saved connection, or a Forge sandbox of the person's SSH config. Blocking."""
    if entry := forge_settings.find(name):
        return entry
    alias = ssh_config.detected().get(name)
    return Connection(name, alias=alias) if alias else None


def _ssh_arguments(place: Place) -> list[str]:
    program, entry = shutil.which("ssh"), _entry(place.sandbox)
    if program is None:
        raise BridgeError(503, "The OpenSSH client is not installed on this computer.")
    if entry is None:
        raise BridgeError(409, f"The SSH connection {place.sandbox} is not here. Add it under SSH connections.")
    if entry.alias:
        return _own_config_arguments(program, entry.alias)
    forge_settings.public_key()
    options = {"BatchMode": "yes", "ConnectTimeout": "10", "ServerAliveInterval": "15", "ServerAliveCountMax": "3",
               "IdentitiesOnly": "yes", "IdentityAgent": "none", "StrictHostKeyChecking": "accept-new",
               "UserKnownHostsFile": forge_settings.known_hosts_path().name, "LogLevel": "INFO"}  # with ERROR, ssh of Windows hides a refused connection
    return [program, "-T", "-F", "none", "-i", str(forge_settings.key_path()),
            *(part for name, value in options.items() for part in ("-o", f"{name}={value}")),
            "-p", str(entry.port), "-l", entry.user, entry.host]


def _own_config_arguments(program: str, alias: str) -> list[str]:
    """The person's own entry and key, without lending the sandbox their agent or their forwards."""
    options = {"BatchMode": "yes", "ConnectTimeout": "10", "ServerAliveInterval": "15", "ServerAliveCountMax": "3",
               "StrictHostKeyChecking": "accept-new", "ClearAllForwardings": "yes", "ForwardAgent": "no",
               "ForwardX11": "no", "RemoteCommand": "none", "LogLevel": "INFO"}
    return [program, "-T", *(part for name, value in options.items() for part in ("-o", f"{name}={value}")), alias]


async def ssh(place: Place, command: str) -> asyncio.subprocess.Process:
    arguments = await asyncio.to_thread(_ssh_arguments, place)
    return await asyncio.create_subprocess_exec(
        *arguments, command, cwd=forge_settings.known_hosts_path().parent,  # some ssh builds for Windows refuse a quoted path
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=NO_WINDOW)


transport: Transport = ssh


def _failure(entry: Connection, said: str) -> BridgeError:
    """What to do about a connection that never reached the agent."""
    text, alias = said.lower(), entry.alias
    if "identification has changed" in text or "host key verification failed" in text:
        remedy = (f"run ssh {alias} in a terminal and follow what it says" if alias
                  else f"open {entry.name} under SSH connections and press Forget server identity")
        message = f"The server's SSH identity changed. If you reinstalled the server, {remedy}. If not, do not connect."
    elif "permission denied" in text and alias:
        message = (f"The server refused the key of {alias} in your SSH config, or the key has a passphrase. "
                   f"Check that ssh {alias} connects without asking for anything.")
    elif "permission denied" in text and entry.forge:
        message = f"Forge refused the key. In Forge, open SSH keys, add ClaudeBridge's key and allow the sandbox {entry.name}."
    elif "permission denied" in text:
        message = f"The server refused the key. Add ClaudeBridge's key to ~/.ssh/authorized_keys of {entry.user} there."
    elif any(sign in text for sign in ("refused", "timed out", "could not resolve", "unreachable", "no route")):
        message = "The server does not answer. Check its address and port, and that it is running."
    elif "python3" in text and "not found" in text:
        message = f"{entry.name} has no python3, which ClaudeBridge needs there."
    else:
        lines = said.strip().splitlines()
        message = f"The connection to {entry.name} ended. Check its settings under SSH connections."
        if lines:
            message += f" ssh said: {lines[-1].strip()[:200]}"
    return BridgeError(502, message)


async def _said(errors: asyncio.StreamReader) -> str:
    """All that ssh wrote; it can come in pieces."""
    text = b""
    try:
        async with asyncio.timeout(3):
            while len(text) < 65536 and (piece := await errors.read(4096)):
                text += piece
    except TimeoutError:
        pass
    return text.decode("utf-8", "replace")


async def open_agent(place: Place, start: dict, wait: float = 40) -> tuple[asyncio.subprocess.Process, dict, bytes]:
    """The running connection and the agent's first answer. BridgeError with a message for the person when it fails."""
    process = await transport(place, await asyncio.to_thread(agent_command))
    entry = await asyncio.to_thread(_entry, place.sandbox) or Connection(place.sandbox)
    try:
        async with asyncio.timeout(wait):
            try:
                process.stdin.write(pack(START, json.dumps({**start, "path": place.path, "root": entry.folder}).encode()))
                await process.stdin.drain()
                frame = await read_frame(process.stdout)
            except (OSError, ValueError):
                frame = None
            if frame is None:
                raise _failure(entry, await _said(process.stderr))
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
        raise BridgeError(504, f"{place.sandbox} did not answer in time.") from None
    except BaseException:
        kill(process)
        raise


async def ask(place: Place, op: str, *, wait: float = 40, **fields) -> tuple[dict, bytes]:
    """One question on a connection of its own."""
    process, answer, data = await open_agent(place, {"op": op, **fields}, wait)
    kill(process)
    await process.wait()
    return answer, data
