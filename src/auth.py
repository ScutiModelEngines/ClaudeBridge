"""The bridge's own ChatGPT login: read auth.json, refresh the access token, write it back."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import httpx

from src.errors import BridgeError

TOKEN_URL = "https://auth.openai.com/oauth/token"
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"  # public client id of the Codex CLI login
REFRESH_MARGIN = 300  # seconds before expiry
LOGIN_HINT = "Run setup.bat and choose the log in option."


@dataclass(frozen=True)
class Credentials:
    access_token: str
    account_id: str


def expires_soon(token: str) -> bool:
    """Read the `exp` claim. An unreadable token counts as valid: a 401 then triggers the refresh."""
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return claims["exp"] - time.time() < REFRESH_MARGIN
    except (IndexError, KeyError, TypeError, ValueError):
        return False


class AuthStore:
    """Owns auth.json. One refresh runs at a time."""

    def __init__(self, directory: Path, http: httpx.AsyncClient) -> None:
        self.path = Path(directory) / "auth.json"
        self.http = http
        self._lock = asyncio.Lock()

    async def credentials(self, rejected: str | None = None) -> Credentials:
        """Return a usable token. `rejected` is a token the backend just refused."""
        # Shielded: a cancelled request must not lose a refresh token the server already rotated.
        return await asyncio.shield(self._credentials(rejected))

    async def _credentials(self, rejected: str | None) -> Credentials:
        async with self._lock:
            data = await asyncio.to_thread(self._read)
            token = data["tokens"]["access_token"]
            if token == rejected or expires_soon(token):
                data = await self._refresh(data)
            tokens = data["tokens"]
            return Credentials(tokens["access_token"], tokens.get("account_id") or "")

    def logged_in(self) -> bool:
        """Whether auth.json holds tokens. Blocking."""
        try:
            self._read()
        except BridgeError:
            return False
        return True

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not (data["tokens"]["access_token"] and data["tokens"]["refresh_token"]):
                raise KeyError("tokens")
        except (OSError, KeyError, TypeError, ValueError) as error:
            raise BridgeError(401, f"No usable bridge login. {LOGIN_HINT}") from error
        return data

    async def _refresh(self, data: dict) -> dict:
        used = data["tokens"]["refresh_token"]
        try:
            response = await self.http.post(TOKEN_URL, data={
                "client_id": CLIENT_ID, "grant_type": "refresh_token", "refresh_token": used})
        except httpx.HTTPError as error:
            raise BridgeError(502, "The login server did not answer.") from error
        if response.status_code in (400, 401, 403):
            raise BridgeError(401, f"The login server refused the refresh. {LOGIN_HINT}")
        try:
            body = response.raise_for_status().json()
            new = {key: body[key] for key in ("id_token", "access_token", "refresh_token") if body.get(key)}
            if "access_token" not in new:
                raise KeyError("access_token")
        except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError) as error:
            raise BridgeError(502, "The login server sent an unusable answer.") from error
        current = await asyncio.to_thread(self._read)
        if current["tokens"]["refresh_token"] != used:  # a new login replaced the file meanwhile
            return current
        current["tokens"].update(new)
        current["last_refresh"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        await asyncio.to_thread(self._write, current)
        return current

    def _write(self, data: dict) -> None:
        temporary = self.path.with_name("auth.json.tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)
