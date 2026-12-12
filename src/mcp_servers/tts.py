"""stdio MCP server: text to speech across the ClaudeBridge routers.

Runs as: python -m src.mcp_servers.tts  (project root on PYTHONPATH)

Writes nothing to stdout except the MCP protocol; depends on no Claude Code
environment variable.
"""
from __future__ import annotations

import asyncio

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from src.mcp_servers.common import RouterError, call, require_routers, save_media
from src.mcp_servers.router_settings import Router

SERVER_NAME = "claudebridge-tts"

MAX_TEXT = 5000
TOTAL_TIMEOUT = 90.0

# Content type -> file suffix for the audio a router may reply with.
_CONTENT_TYPE_SUFFIX = {
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/wave": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/m4a": ".m4a",
    "audio/mp4": ".m4a",
    "audio/flac": ".flac",
    "audio/webm": ".webm",
    "audio/aac": ".aac",
}

server = MCPServer(name=SERVER_NAME)


def _parse_tts(_router: Router, response) -> tuple[bytes, str] | None:
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    suffix = _CONTENT_TYPE_SUFFIX.get(content_type)
    if suffix is None or not response.content:
        return None
    return response.content, suffix


@server.tool()
async def speak(text: str, voice: str = "", model: str = "") -> list[TextContent]:
    """Speak text through a ClaudeBridge router and save the audio to a file."""
    if not isinstance(text, str) or not text.strip():
        raise ToolError("refused: empty text")
    text = text.strip()
    if len(text) > MAX_TEXT:
        raise ToolError(
            f"refused: text is {len(text)} characters, maximum {MAX_TEXT}"
        )

    def build(_router: Router, selected_model: str) -> dict:
        body = {"input": text}
        if selected_model:
            body["model"] = selected_model
        if voice:
            body["voice"] = voice
        return {"method": "POST", "path": "/v1/audio/speech", "json": body}

    try:
        router, (audio, suffix) = await call(
            require_routers(),
            build,
            _parse_tts,
            timeout=TOTAL_TIMEOUT,
            model=model,
            kind="audio",
            subtype="speech",
            retry_after_timeout=False,
        )
    except RouterError as exc:
        raise ToolError(str(exc)) from exc
    path = await asyncio.to_thread(save_media, audio, suffix)
    return [TextContent(type="text", text=f"Speech from {router.name}:\nSaved: {path.absolute()}")]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
