"""stdio MCP server: speech to text through FreeRouter.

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

from src.mcp_servers.router_calls import RouterError, call, require_router

SERVER_NAME = "claudebridge-stt"

ALLOWED_SUFFIXES = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"}
MAX_BYTES = 25 * 1024 * 1024
TOTAL_TIMEOUT = 90.0

_CONTENT_TYPE_BY_SUFFIX = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
    ".webm": "audio/webm",
}

server = MCPServer(name=SERVER_NAME)


def _parse_stt(response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    text = payload.get("text")
    return text if isinstance(text, str) and text.strip() else None


@server.tool()
async def transcribe(path: str, language: str = "") -> list[TextContent]:
    """Transcribe a local audio file through FreeRouter."""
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

    try:
        router = require_router()
        file_bytes = await asyncio.to_thread(audio.read_bytes)
        transcript = await call(
            router, "/v1/audio/transcriptions", _parse_stt, timeout=TOTAL_TIMEOUT,
            data={"response_format": "json", **({"language": language} if language else {})},
            files={"file": (audio.name, file_bytes, _CONTENT_TYPE_BY_SUFFIX[suffix])},
        )
    except RouterError as exc:
        raise ToolError(str(exc)) from exc
    return [TextContent(type="text", text=transcript)]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
