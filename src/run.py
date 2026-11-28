"""Start the bridge: `uv run python -m src.run`."""
import os
from pathlib import Path

import uvicorn

from src.app import build_app

HOST = "127.0.0.1"  # hard-coded: the bridge spends the owner's plan quota
DEFAULT_PORT = 29654


def auth_dir() -> Path:
    return Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-codex-bridge")


if __name__ == "__main__":
    uvicorn.run(build_app(auth_dir()), host=HOST, port=int(os.environ.get("BRIDGE_PORT") or DEFAULT_PORT))
