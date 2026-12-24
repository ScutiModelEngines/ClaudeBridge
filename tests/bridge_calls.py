"""Calls a bridge whose backend is a function of the test."""
import asyncio
import json

import httpx

from src.app import build_app
from tests.helpers import token, write_auth

REQUEST = {"model": "gpt-x", "messages": [{"role": "user", "content": "hi"}]}


def sse(*events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode()


OK = sse({"type": "response.output_text.delta", "delta": "a b"},
         {"type": "response.completed", "response": {"usage": {"input_tokens": 1, "output_tokens": 1}}})


def post(tmp_path, handler, body=REQUEST, headers=None, path="/v1/messages?beta=true", **options):
    write_auth(tmp_path, token(3600))
    app = build_app(tmp_path, httpx.MockTransport(handler), **options)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            content = body if isinstance(body, bytes) else json.dumps(body).encode()
            return await client.post(path, content=content, headers=headers or {})

    return asyncio.run(run())


def never(request):
    raise AssertionError("upstream must not be called")
