"""Keys protected with secret.key in the bridge folder, where there is no Windows DPAPI. Blocking.

A key is never logged or printed. Losing secret.key loses the saved keys; it is never made anew over keys that exist.
"""
from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from src.bridge_folder import bridge_dir

NAME = "secret.key"


def _cipher(path: Path, create: bool) -> Fernet | None:
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                file.write(Fernet.generate_key())
        except FileExistsError:
            pass
    try:
        return Fernet(path.read_bytes())
    except (OSError, ValueError):
        return None


def protect(text: str, folder: Path | None = None) -> str | None:
    try:
        cipher = _cipher((folder or bridge_dir()) / NAME, create=True)
    except OSError:
        return None
    return cipher.encrypt(text.encode()).decode() if cipher else None


def unprotect(token: str, folder: Path | None = None) -> str | None:
    """The key; None when it cannot be decrypted."""
    cipher = _cipher((folder or bridge_dir()) / NAME, create=False)
    try:
        return cipher.decrypt(token.encode()).decode() if cipher else None
    except InvalidToken:
        return None
