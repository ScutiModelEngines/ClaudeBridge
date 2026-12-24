"""A router on the test port that serves every provider of the router checks."""
from __future__ import annotations

import asyncio
import json

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

PORT = 29903
BASE = f"http://127.0.0.1:{PORT}"
FAKE_KEY = "fake-router-key"
OWN_TOKEN = "own-claude-token"  # the Claude choice's own, never a router's


class FakeRouter:
    """Echo a Claude id on OmniRoute, independent of the requested model."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, dict]] = []
        self.paths: list[str] = []
        self.credentials: list[tuple[str, str]] = []  # where each model request went and what it carried
        app = Starlette(routes=[
            Route("/{provider}/v1/models", self.models),
            Route("/{provider}/v1/messages/count_tokens", self.count, methods=["POST"]),
            Route("/{provider}/v1/messages", self.answer, methods=["POST"]),
        ])
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="critical"))

    async def __aenter__(self) -> FakeRouter:
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            if self.task.done():
                await self.task
                raise RuntimeError(f"Could not bind port {PORT}")
            await asyncio.sleep(0.05)
        return self

    async def __aexit__(self, *error) -> None:
        self.server.should_exit = True
        await self.task

    async def models(self, request) -> JSONResponse:
        self.paths.append(str(request.url.path) + ("?" + request.url.query if request.url.query else ""))
        if request.path_params["provider"] == "slow":
            await asyncio.sleep(5)  # longer than a first version waited
        provider = request.path_params["provider"]
        sent = (request.headers.get("x-api-key") if provider == "anthropic"
                else request.headers.get("authorization", "").removeprefix("Bearer "))
        if provider == "denied" or sent != FAKE_KEY:
            return JSONResponse({}, 401)
        return JSONResponse({"data": [{"id": "vendor/sonnet-family", "context_length": 96000},
                                      {"id": "vendor/other"}]})

    async def count(self, request) -> JSONResponse:
        self.paths.append(request.url.path)
        if request.headers.get("authorization") != f"Bearer {FAKE_KEY}":
            return JSONResponse({}, 401)
        return JSONResponse({"input_tokens": 50})

    async def answer(self, request) -> JSONResponse | StreamingResponse:
        provider = request.path_params["provider"]
        key = OWN_TOKEN if provider == "claude" else FAKE_KEY
        self.credentials.append((provider, " ".join(filter(None, (request.headers.get("authorization"),
                                                                    request.headers.get("x-api-key"))))))
        wanted = (None, FAKE_KEY) if provider == "anthropic" else (f"Bearer {key}", None)
        if (request.headers.get("authorization"), request.headers.get("x-api-key")) != wanted:
            return JSONResponse({"type": "error", "error": {"type": "authentication_error", "message": "refused"}}, 401)
        body = await request.json()
        self.requests.append((provider, body))
        tool_names = {tool.get("name") for tool in body.get("tools", [])}
        history = json.dumps(body["messages"])
        tool = None
        if "CHECK-READ" in history:
            fixture_tools = [
                ("toolu_read", "Read", {"file_path": str(self.read_path)}),
                ("toolu_create", "TaskCreate", {"subject": "Check fixture", "description": "Check local fixture"}),
                ("toolu_update", "TaskUpdate", {"taskId": "1", "status": "completed"}),
            ]
            tool = next(((id_, name, args) for id_, name, args in fixture_tools
                         if name in tool_names and id_ not in history), None)
        blocks = []
        if provider in ("free", "omni") and len(tool_names) > 1:
            blocks.append({"type": "thinking", "thinking": "Fixture reasoning", "signature": ""})
        if tool:
            id_, name, args = tool
            blocks.append({"type": "tool_use", "id": id_, "name": name, "input": args})
        else:
            blocks.append({"type": "text", "text": "ROUTER DONE"})
        model = "claude-sonnet-5-5" if provider == "omni" else body["model"]
        reason = "tool_use" if tool else "end_turn"
        message = {"id": f"msg_{len(self.requests)}", "type": "message", "role": "assistant", "model": model,
                   "content": blocks, "stop_reason": reason, "stop_sequence": None,
                   "usage": {"input_tokens": 50, "output_tokens": 12}}
        if not body.get("stream"):
            return JSONResponse(message)

        async def chunks():
            yield event("message_start", message={**message, "content": [], "stop_reason": None})
            for index, block in enumerate(blocks):
                key = {"thinking": "thinking", "text": "text", "tool_use": "input"}[block["type"]]
                start = {**block, key: {} if key == "input" else ""}
                yield event("content_block_start", index=index, content_block=start)
                delta = ({"type": "input_json_delta", "partial_json": json.dumps(block[key])} if key == "input"
                         else {"type": f"{key}_delta", key: block[key]})
                yield event("content_block_delta", index=index, delta=delta)
                if key == "thinking":
                    yield event("content_block_delta", index=index, delta={"type": "signature_delta", "signature": ""})
                yield event("content_block_stop", index=index)
            yield event("message_delta", delta={"stop_reason": reason, "stop_sequence": None},
                        usage={"output_tokens": 12})
            yield event("message_stop")

        return StreamingResponse(chunks(), media_type="text/event-stream")


def event(kind: str, **fields) -> str:
    return f"event: {kind}\ndata: {json.dumps(dict(type=kind, **fields))}\n\n"
