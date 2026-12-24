"""stdio MCP server: image generation through FreeRouter.

Runs as: python -m src.mcp_servers.image  (project root on PYTHONPATH)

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

SERVER_NAME = "claudebridge-image"
MAX_PROMPT = 4000
IMAGE_MAX_BYTES = 25 * 1024 * 1024
IMAGE_TIMEOUT = 180.0

server = MCPServer(name=SERVER_NAME)


def _image_suffix(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    return None


@server.tool()
async def generate_image(
    prompt: str, size: str = ""
) -> list[TextContent]:
    """Generate an image through FreeRouter."""
    if not prompt or not prompt.strip():
        raise ToolError("refused: empty prompt")
    prompt = prompt.strip()
    if len(prompt) > MAX_PROMPT:
        raise ToolError(
            f"refused: prompt is {len(prompt)} characters, maximum {MAX_PROMPT}"
        )

    async def parse(response):
        payload = response.json()
        images = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(images, list):
            return None
        for item in images:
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
                        data = await fetch_media(router, value, max_bytes=IMAGE_MAX_BYTES)
                except (RouterError, ValueError):
                    continue
                if len(data) <= IMAGE_MAX_BYTES and (suffix := _image_suffix(data)):
                    return data, suffix
        return None

    try:
        router = require_router()
        data, suffix = await call(router, "/v1/images/generations", parse, timeout=IMAGE_TIMEOUT,
                                  json={"prompt": prompt, **({"size": size} if size else {})})
        path = save_media(data, suffix).absolute()
    except RouterError as exc:
        raise ToolError(str(exc)) from exc
    except OSError:
        raise ToolError("Could not save the generated image.") from None

    return [TextContent(type="text", text=f"Saved: {path}")]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
