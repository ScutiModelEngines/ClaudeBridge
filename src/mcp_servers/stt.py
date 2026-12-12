"""stdio MCP server: speech to text across the ClaudeBridge routers.

Runs as: python -m src.mcp_servers.stt  (project root on PYTHONPATH)

Writes nothing to stdout except the MCP protocol; depends on no Claude Code
environment variable.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from src.mcp_servers.common import RouterError, call, require_routers
from src.mcp_servers.router_settings import Router

SERVER_NAME = "claudebridge-stt"

ALLOWED_SUFFIXES = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"}
MAX_BYTES = 25 * 1024 * 1024
TOTAL_TIMEOUT = 90.0

# Suffix -> content type for the uploaded file part.
_CONTENT_TYPE_BY_SUFFIX = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
}

server = MCPServer(name=SERVER_NAME)


def _parse_stt(_router: Router, response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    text = payload.get("text")
    return text if isinstance(text, str) and text.strip() else None


@server.tool()
async def transcribe(path: str, language: str = "", model: str = "") -> list[TextContent]:
    """Transcribe a local audio file through a ClaudeBridge router."""
    audio = Path(path)
    if not audio.is_absolute():
        raise ToolError("refused: path must be absolute")
    if not audio.is_file() or audio.is_symlink():
        raise ToolError("refused: path must be a regular file")
    suffix = audio.suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ToolError(
            f"refused: suffix {suffix!r} not allowed; "
            f"allowed: {', '.join(sorted(ALLOWED_SUFFIXES))}"
        )
    size = audio.stat().st_size
    if size > MAX_BYTES:
        raise ToolError(
            f"refused: file is {size} bytes, maximum {MAX_BYTES} (25 MB)"
        )

    def build(router: Router, selected_model: str) -> dict:
        data = {}
        if selected_model:
            data["model"] = selected_model
        if router.name == "freellmapi":
            data["model"] = selected_model or "auto"
            data["response_format"] = "json"
        if language:
            data["language"] = language
        return {
            "method": "POST",
            "path": "/v1/audio/transcriptions",
            "data": data,
            "files": {"file": (audio.name, file_bytes, _CONTENT_TYPE_BY_SUFFIX[suffix])},
        }

    try:
        routers = require_routers()
        file_bytes = await asyncio.to_thread(audio.read_bytes)
        router, transcript = await call(
            routers,
            build,
            _parse_stt,
            timeout=TOTAL_TIMEOUT,
            model=model,
            kind="audio",
            subtype="transcription",
        )
    except RouterError as exc:
        raise ToolError(str(exc)) from exc
    return [TextContent(type="text", text=f"Transcription from {router.name}:\n{transcript}")]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
