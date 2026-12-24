"""stdio MCP server: video generation through FreeRouter.

Runs as: python -m src.mcp_servers.video  (project root on PYTHONPATH)

Writes nothing to stdout except the MCP protocol; depends on no Claude Code
 environment variable.
"""
from __future__ import annotations

import base64

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from src.mcp_servers.media import fetch_media, save_media
from src.mcp_servers.router_calls import RouterError, call, require_router

SERVER_NAME = "claudebridge-video"
MAX_PROMPT = 4000
VIDEO_MAX_BYTES = 200 * 1024 * 1024
VIDEO_TOTAL_TIMEOUT = 600.0

server = MCPServer(name=SERVER_NAME)


def _video_suffix(data: bytes) -> str | None:
    if data[4:8] == b"ftyp" and data[8:12] in (
        b"isom", b"iso2", b"iso3", b"iso4", b"iso5", b"iso6", b"iso7", b"iso8", b"iso9",
        b"mp41", b"mp42", b"avc1", b"M4V ", b"dash", b"cmfc", b"cmfs",
    ):
        return ".mp4"
    # EBML alone also identifies Matroska; require the WebM DocType.
    if data.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in data[:4096]:
        return ".webm"
    return None


@server.tool()
async def generate_video(prompt: str) -> list[TextContent]:
    """Generate a video through FreeRouter."""
    if not prompt or not prompt.strip():
        raise ToolError("refused: empty prompt")
    prompt = prompt.strip()
    if len(prompt) > MAX_PROMPT:
        raise ToolError(
            f"refused: prompt is {len(prompt)} characters, maximum {MAX_PROMPT}"
        )

    async def parse(response):
        # Depending on the provider: the video itself, or JSON that holds or links it.
        if "json" not in response.headers.get("content-type", ""):
            data = response.content
            if len(data) <= VIDEO_MAX_BYTES and (suffix := _video_suffix(data)):
                return data, suffix
            return None

        payload = response.json()
        videos = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(videos, list):
            return None
        for item in videos:
            if not isinstance(item, dict):
                continue
            for field in ("b64_json", "url"):
                value = item.get(field)
                if not isinstance(value, str) or not value:
                    continue
                try:
                    if field == "b64_json":
                        data = base64.b64decode(value, validate=True)
                    else:
                        data = await fetch_media(router, value, max_bytes=VIDEO_MAX_BYTES)
                except (RouterError, ValueError):
                    continue
                if len(data) <= VIDEO_MAX_BYTES and (suffix := _video_suffix(data)):
                    return data, suffix
        return None

    try:
        router = require_router()
        data, suffix = await call(router, "/v1/videos/generations", parse, timeout=VIDEO_TOTAL_TIMEOUT,
                                  json={"prompt": prompt})
        path = save_media(data, suffix).absolute()
    except RouterError as exc:
        raise ToolError(str(exc)) from exc
    except OSError:
        raise ToolError("Could not save the generated video.") from None

    return [TextContent(type="text", text=f"Saved: {path}")]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
