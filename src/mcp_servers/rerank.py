"""stdio MCP server: rerank through FreeRouter.

Runs as: python -m src.mcp_servers.rerank  (project root on PYTHONPATH)

Writes nothing to stdout except the MCP protocol; depends on no Claude Code
environment variable.
"""
from __future__ import annotations

import math

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from src.mcp_servers.router_calls import RouterError, call, require_router

SERVER_NAME = "claudebridge-rerank"
MAX_DOCUMENTS = 100
MAX_CHARS = 20000
MIN_TOP_N = 1
MAX_TOP_N = 100
MAX_EXCERPT = 200

server = MCPServer(name=SERVER_NAME)


def _validate(query: str, documents: list[str], top_n: int) -> None:
    if not query or not query.strip():
        raise ToolError("refused: empty query")
    if len(query) > MAX_CHARS:
        raise ToolError(f"refused: query is {len(query)} characters, maximum {MAX_CHARS}")
    if not isinstance(documents, list) or not documents:
        raise ToolError("refused: documents must be a non-empty list")
    if len(documents) > MAX_DOCUMENTS:
        raise ToolError(f"refused: {len(documents)} documents, maximum {MAX_DOCUMENTS}")
    for document in documents:
        if not isinstance(document, str):
            raise ToolError("refused: every document must be a string")
        if len(document) > MAX_CHARS:
            raise ToolError(f"refused: document is {len(document)} characters, maximum {MAX_CHARS}")
    if (
        not isinstance(top_n, int)
        or isinstance(top_n, bool)
        or top_n < MIN_TOP_N
        or top_n > MAX_TOP_N
    ):
        raise ToolError(f"refused: top_n must be an integer between {MIN_TOP_N} and {MAX_TOP_N}")


@server.tool()
async def rerank(
    query: str, documents: list[str], top_n: int = 5
) -> list[TextContent]:
    """Rerank documents by relevance, returning zero-based indices, scores and excerpts, best first."""
    _validate(query, documents, top_n)

    def parse(response) -> list[tuple[int, int | float]] | None:
        payload = response.json()
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list) or not results:
            return None
        ranked = []
        for item in results:
            if not isinstance(item, dict):
                return None
            index, score = item.get("index"), item.get("relevance_score")
            if type(index) is not int or not 0 <= index < len(documents):
                return None
            if type(score) not in (int, float) or (isinstance(score, float) and not math.isfinite(score)):
                return None
            ranked.append((index, score))
        return sorted(ranked, key=lambda item: item[1], reverse=True)[:top_n]

    try:
        results = await call(require_router(), "/v1/rerank", parse, timeout=60,
                             json={"query": query, "documents": documents, "top_n": top_n})
    except RouterError as exc:
        raise ToolError(str(exc)) from exc

    lines = [f"Rerank ({len(results)} documents):"]
    for index, score in results:
        lines.append(f"- [{index}] score={score} {documents[index][:MAX_EXCERPT]}")
    return [TextContent(type="text", text="\n".join(lines))]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
