"""stdio MCP server: decisions across the ClaudeBridge routers.

Runs as: python -m src.mcp_servers.decision  (project root on PYTHONPATH)

Writes nothing to stdout except the MCP protocol; depends on no Claude Code
environment variable.
"""
from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import TextContent

from src.mcp_servers.router_calls import RouterError, call, require_routers

SERVER_NAME = "claudebridge-decision"
MAX_QUESTIONS = 20
MAX_CHARS = 20000

server = MCPServer(name=SERVER_NAME)


def _validate(state: str, questions: dict, model: str) -> None:
    if not isinstance(state, str) or not state.strip():
        raise ToolError("refused: state must be a non-empty string")
    if len(state) > MAX_CHARS:
        raise ToolError(f"refused: state is {len(state)} characters, maximum {MAX_CHARS}")
    if not isinstance(questions, dict) or not questions:
        raise ToolError("refused: questions must be a non-empty object")
    if len(questions) > MAX_QUESTIONS:
        raise ToolError(f"refused: {len(questions)} questions, maximum {MAX_QUESTIONS}")
    for name, question in questions.items():
        if not isinstance(name, str) or not name:
            raise ToolError("refused: every question name must be a non-empty string")
        if not isinstance(question, dict):
            raise ToolError(f"refused: question {name!r} must be an object")
        if question.get("type") not in ("choice", "noul", "score"):
            raise ToolError(f"refused: question {name!r} type must be choice, noul, or score")
        instructions = question.get("instructions")
        if not isinstance(instructions, str) or not instructions.strip():
            raise ToolError(f"refused: question {name!r} needs non-empty string instructions")
        if "criteria" in question and question["criteria"] is not None:
            if not isinstance(question["criteria"], (dict, list, str, int, float, bool)):
                raise ToolError(f"refused: question {name!r} criteria must be a JSON value")
    if not isinstance(model, str):
        raise ToolError("refused: model must be a string")


@server.tool()
async def decide(state: str, questions: dict, model: str = "") -> list[TextContent]:
    """Answer questions about a state and return the answers object as JSON text.

    Pass questions as an object keyed by question name. Each value must contain
    a type ("choice", "noul", or "score") and an instructions string. Include
    criteria when needed for the question. Leave model empty to let the router
    choose. The result names the router that answered.
    """
    _validate(state, questions, model)

    def build(_router, selected_model: str) -> dict:
        body = {"state": state, "questions": questions}
        if selected_model:
            body["model"] = selected_model
        return {"method": "POST", "path": "/v1/systemone", "json": body}

    def parse(_router, response) -> str | None:
        payload = response.json()
        answers = payload.get("answers") if isinstance(payload, dict) else None
        return json.dumps(answers, allow_nan=False) if isinstance(answers, dict) else None

    try:
        router, answers = await call(require_routers(), build, parse, timeout=60, model=model)
    except RouterError as exc:
        raise ToolError(str(exc)) from exc

    return [
        TextContent(type="text", text=f"Decisions from {router.name}:"),
        TextContent(type="text", text=answers),
    ]


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
