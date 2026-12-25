"""The bridge's per-user folder."""
import os
from pathlib import Path


def bridge_dir() -> Path:
    """~/.claude-bridge, the same folder the web UI and the PowerShell tools read."""
    return Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-bridge")
