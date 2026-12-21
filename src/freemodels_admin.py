"""FreeLLMAPI dashboard login, so the bridge can switch a disabled model on.

The email and the DPAPI-protected password live in `~/.claude-bridge/freellmapi-admin.json`,
apart from routers.json. The password is never returned, logged or put in an error message.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import httpx

from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.providers import _decrypt_key, _protect_key

_TIMEOUT = 20.0


def _path() -> Path:
    return bridge_dir() / "freellmapi-admin.json"


def _read() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def has_login() -> bool:
    data = _read()
    return bool(data.get("email") and data.get("password"))


def save_login(email: str, password: str) -> None:
    """Blocking. Raises OSError when the password cannot be protected."""
    protected = _protect_key(password)
    if protected is None:
        raise OSError("The password could not be protected.")
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"email": email, "password": protected}, file)
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def _login() -> tuple[str, str] | None:
    data = _read()
    password = _decrypt_key(data["password"]) if isinstance(data.get("password"), str) else None
    email = data.get("email")
    return (email, password) if isinstance(email, str) and email and password else None


async def enable_model(base_url: str, request_name: str, *, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """Switch the FreeLLMAPI model with this request name on. Returns "enabled" or "already enabled".

    One login per call; a 429 on login is a 15 minute lockout at FreeLLMAPI, so it is never retried.
    """
    login = await _async(_login)
    if login is None:
        raise BridgeError(409, "Save the FreeLLMAPI dashboard login first.")
    async with httpx.AsyncClient(transport=transport, timeout=_TIMEOUT, follow_redirects=False,
                                 trust_env=False) as client:
        try:
            response = await client.post(f"{base_url}/api/auth/login",
                                         json={"email": login[0], "password": login[1]})
            if response.status_code == 429:
                raise BridgeError(429, "FreeLLMAPI locked the login for a while. Try again later.")
            if response.status_code != 200:
                raise BridgeError(502, "FreeLLMAPI refused the dashboard login.")
            headers = {"Authorization": f"Bearer {response.json()['token']}"}
            models = (await client.get(f"{base_url}/api/models", headers=headers)).json()
            match = next((m for m in models if isinstance(m, dict)
                          and (m.get("qualifiedModelId") or m.get("modelId")) == request_name), None)
            if match is None:
                raise BridgeError(404, "FreeLLMAPI does not list this model.")
            if match.get("enabled"):
                return "already enabled"
            patched = await client.patch(f"{base_url}/api/models/{match['id']}", headers=headers,
                                         json={"enabled": True})
            if patched.status_code >= 300:
                raise BridgeError(502, "FreeLLMAPI refused to enable the model.")
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise BridgeError(502, "FreeLLMAPI did not answer as expected.") from None
    return "enabled"


async def _async(function):
    import asyncio
    return await asyncio.to_thread(function)
