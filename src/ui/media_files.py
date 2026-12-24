"""Which files are media, and where the media tools save them."""
from __future__ import annotations

from pathlib import Path

from src.mcp_servers.router_settings import bridge_dir

MEDIA_TYPES = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "webp": "image/webp", "gif": "image/gif",
    "wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg",
    "flac": "audio/flac", "m4a": "audio/mp4", "aac": "audio/aac",
    "mp4": "video/mp4", "webm": "video/webm",
}


def media_file(name: str) -> Path | None:
    """A plain file name with an allowed media suffix under the bridge dir; None when it is unsafe to serve."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    if "." not in name:
        return None
    suffix = name.rsplit(".", 1)[-1].lower()
    if suffix not in MEDIA_TYPES:
        return None
    return bridge_dir() / "media" / name
