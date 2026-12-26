"""The password of the server version and its signed-in browsers, in server-access.json.

The first password needs a setup code from the log. No message or log line holds a password or a session token.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from src.errors import BridgeError

SESSION_SECONDS = 30 * 24 * 3600
MIN_PASSWORD = 10
_MAX_PASSWORD = 256
_TRIES, _WINDOW = 5, 60

log = logging.getLogger("src.server")


def _hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024).hex()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, folder: Path) -> None:
        self._path = folder / "server-access.json"
        self._data = self._read()
        self._lock = asyncio.Lock()
        self._failures: list[float] = []
        self.setup_code = None if self.has_password else secrets.token_hex(5)

    @property
    def has_password(self) -> bool:
        return bool(self._data.get("hash"))

    def announce(self) -> None:
        if self.setup_code:
            log.warning("ClaudeBridge has no password yet. Setup code: %s", self.setup_code)

    def _read(self) -> dict:
        try:
            data = json.loads(self._path.read_bytes())
        except FileNotFoundError:
            return {}
        # A damaged file must stop the start: read as empty, it would offer the first-password page again.
        if not isinstance(data, dict) or not data.get("hash"):
            raise ValueError(f"{self._path.name} is damaged. Delete it to set a new password.")
        return data

    def _write(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self._path.parent, prefix=self._path.name)  # mode 0600
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file)
            os.replace(name, self._path)
        finally:
            Path(name).unlink(missing_ok=True)

    def signed_in(self, token: str | None) -> bool:
        return bool(token) and self._data.get("sessions", {}).get(_digest(token), 0) > time.time()

    # shortcut: one limit for everybody, since Docker can hide the caller's address; a limit per user when there are users
    async def _guarded(self, check: Callable[[], bool], refusal: str) -> None:
        now = time.monotonic()
        self._failures = [at for at in self._failures if now - at < _WINDOW]
        if len(self._failures) >= _TRIES:
            raise BridgeError(429, "Too many tries. Wait a minute and try again.")
        if not await asyncio.to_thread(check):
            self._failures.append(now)
            raise BridgeError(401, refusal)

    async def set_first_password(self, code: str, password: str) -> str:
        async with self._lock:
            if self.has_password:
                raise BridgeError(409, "A password is already set. Reload the page and sign in.")
            await self._guarded(lambda: hmac.compare_digest(code.strip().lower().encode(), (self.setup_code or "").encode()),
                                "The setup code is wrong.")
            token = await self._set_password(password)
            self.setup_code = None
            return token

    async def sign_in(self, password: str) -> str:
        async with self._lock:
            if not self.has_password:
                raise BridgeError(409, "No password is set yet. Reload the page.")
            await self._guarded(lambda: self._matches(password), "The password is wrong.")
            return await self._add_session(self._data)

    async def change_password(self, current: str, password: str) -> str:
        """Signs out every browser. The token is for the one that asked."""
        async with self._lock:
            await self._guarded(lambda: self._matches(current), "The current password is wrong.")
            return await self._set_password(password)

    async def sign_out(self, token: str) -> None:
        async with self._lock:
            sessions = {key: until for key, until in self._data.get("sessions", {}).items() if key != _digest(token)}
            await self._save({**self._data, "sessions": sessions})

    def _matches(self, password: str) -> bool:
        return len(password) <= _MAX_PASSWORD and hmac.compare_digest(
            _hash(password, bytes.fromhex(self._data["salt"])), self._data["hash"])

    async def _set_password(self, password: str) -> str:
        if not MIN_PASSWORD <= len(password) <= _MAX_PASSWORD:
            raise BridgeError(400, f"Use {MIN_PASSWORD} to {_MAX_PASSWORD} characters.")
        salt = secrets.token_bytes(16)
        hashed = await asyncio.to_thread(_hash, password, salt)
        return await self._add_session({"salt": salt.hex(), "hash": hashed})

    async def _add_session(self, data: dict) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        live = {key: until for key, until in data.get("sessions", {}).items() if until > now}
        await self._save({**data, "sessions": {**live, _digest(token): now + SESSION_SECONDS}})
        return token

    async def _save(self, fresh: dict) -> None:
        try:
            await asyncio.to_thread(self._write, fresh)
        except OSError:
            raise BridgeError(503, "Unable to save the sign-in.") from None
        self._data = fresh
