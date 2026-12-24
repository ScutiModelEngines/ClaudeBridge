"""stdio MCP server: embeddings across the ClaudeBridge routers.

Runs as: python -m src.mcp_servers.embeddings  (project root on PYTHONPATH)

Writes nothing to stdout except the MCP protocol; depends on no Claude Code
environment variable.
"""
from __future__ import annotations

import asyncio
import json
import math

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from src.mcp_servers.media import save_media
from src.mcp_servers.router_calls import RouterError, call, require_routers

SERVER_NAME = "claudebridge-embeddings"
MAX_TEXTS = 32
MAX_CHARS = 20000

server = MCPServer(name=SERVER_NAME)


def _validate(texts: list[str], model: str) -> None:
    if not isinstance(texts, list) or not texts:
        raise ToolError("refused: texts must be a non-empty list")
    if len(texts) > MAX_TEXTS:
        raise ToolError(f"refused: {len(texts)} texts, maximum {MAX_TEXTS}")
    for text in texts:
        if not isinstance(text, str):
            raise ToolError("refused: every text must be a string")
        if len(text) > MAX_CHARS:
            raise ToolError(f"refused: text is {len(text)} characters, maximum {MAX_CHARS}")
    if not isinstance(model, str):
        raise ToolError("refused: model must be a string")


@server.tool()
async def embed_texts(texts: list[str], model: str = "") -> list[TextContent]:
    """Embed up to 32 texts and save the model, texts and vectors to a JSON file.

    Returns the path, count, dimension and router name, never the vectors.
    Leave model empty for automatic selection.
    """
    _validate(texts, model)

    def build(_router, selected_model: str) -> dict:
        body = {"input": texts}
        if selected_model:
            body["model"] = selected_model
        return {"method": "POST", "path": "/v1/embeddings", "json": body}

    def parse(_router, response) -> tuple[str, list[list[float]]] | None:
        payload = response.json()
        if not isinstance(payload, dict):
            return None
        model_name, data = payload.get("model"), payload.get("data")
        if not isinstance(model_name, str) or not model_name:
            return None
        if not isinstance(data, list) or len(data) != len(texts):
            return None
        vectors = []
        for item in data:
            vector = item.get("embedding") if isinstance(item, dict) else None
            if not isinstance(vector, list) or not vector:
                return None
            if vectors and len(vector) != len(vectors[0]):
                return None
            if any(
                type(value) not in (int, float)
                or (isinstance(value, float) and not math.isfinite(value))
                for value in vector
            ):
                return None
            vectors.append(vector)
        return model_name, vectors

    try:
        router, (model_name, vectors) = await call(
            require_routers(), build, parse, timeout=60, model=model, kind="embedding"
        )
        payload = {"model": model_name, "texts": texts, "vectors": vectors}
        path = await asyncio.to_thread(save_media, json.dumps(payload).encode("utf-8"), ".json")
    except RouterError as exc:
        raise ToolError(str(exc)) from exc
    except OSError:
        raise ToolError("Could not save embeddings.") from None

    return [TextContent(
        type="text",
        text=f"Saved: {path}\n{len(vectors)} embedding(s), dimension {len(vectors[0])}\nRouter: {router.name}",
    )]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
