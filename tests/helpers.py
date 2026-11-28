"""Fake login files and tokens shared by the tests."""
import base64
import json
import time


def token(expires_in: int, name: str = "t") -> str:
    claims = json.dumps({"exp": time.time() + expires_in, "n": name}).encode()
    return f"h.{base64.urlsafe_b64encode(claims).decode().rstrip('=')}.s"


def write_auth(directory, access: str) -> None:
    (directory / "auth.json").write_text(json.dumps({
        "auth_mode": "chatgpt", "extra": 1,
        "tokens": {"access_token": access, "refresh_token": "r1", "account_id": "acc"}}), encoding="utf-8")
