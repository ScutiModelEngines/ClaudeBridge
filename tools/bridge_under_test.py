"""The real bridge on a test port with a fake backend in place of Codex: no plan quota, no ChatGPT login."""
from __future__ import annotations

import asyncio
import base64
import json
import socket
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
import uvicorn

from src import message_relay
from src.app import build_app
from src.tiers import load_tiers

PORT = 29901  # testing block
WINDOW = 300_000  # the context window the fake model list gives every tier model
ALLOWED, BLOCKED = "40+2", "40+3"  # the two commands of the auto mode check; both only print a number
BLOCK_REASON = "[Update Check] blocked by the fake model"


@dataclass(frozen=True)
class Request:
    """One model request: what Claude Code sent and what the bridge made of it."""
    body: dict
    payload: dict

    @property
    def is_main(self) -> bool:
        """A request of the conversation itself, which carries the tools."""
        return len(self.body.get("tools") or []) > 1

    def history_blocks(self) -> list[str]:
        """The block types of the earlier answers in the request."""
        return [block["type"] for message in self.body["messages"] if message["role"] == "assistant"
                and isinstance(message["content"], list) for block in message["content"]]


class FakeBackend:
    """Stands in for Codex. The prompt text decides what the model "does"."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        events = []
        if payload["reasoning"].get("summary"):
            events = [{"type": "response.reasoning_summary_text.delta", "summary_index": 0, "delta": "Checking"},
                      {"type": "response.output_item.done", "item": {"type": "reasoning", "encrypted_content": "X"}}]
        events.append({"type": "response.output_item.done", "item": self._item(payload)})
        events.append({"type": "response.completed", "response": {"usage": {"input_tokens": 5, "output_tokens": 5}}})
        return httpx.Response(200, content="".join(f"data: {json.dumps(event)}\n\n" for event in events).encode())

    def _item(self, payload: dict) -> dict:
        asked = json.dumps(payload["input"])
        if "<block>" in payload["instructions"]:  # auto mode asks whether an action may run
            verdict = (f"<block>yes</block><category>Update Check</category><reason>{BLOCK_REASON}</reason>"
                       if BLOCKED in asked else "<block>no</block>")
            return self._text(verdict)
        answered = any(item["type"] == "function_call_output" for item in payload["input"])
        has_bash = any(tool.get("name") == "Bash" for tool in payload.get("tools") or [])
        for marker, number in (("CHECK-ALLOW", ALLOWED), ("CHECK-BLOCK", BLOCKED)):
            if marker in asked and has_bash and not answered:
                return {"type": "function_call", "call_id": "call_check", "name": "Bash",
                        "arguments": json.dumps({"command": f"node -p {number}", "description": "Print a number"})}
        return self._text("DONE")

    @staticmethod
    def _text(text: str) -> dict:
        return {"type": "message", "content": [{"type": "output_text", "text": text}]}


class BridgeUnderTest:
    """The real bridge on the test port, recording the requests it gets."""

    def __init__(self, auth_dir: Path) -> None:
        self.requests: list[Request] = []
        self.paths: list[str] = []
        original = message_relay.to_codex

        def record(body, *args):
            payload, names = original(body, *args)
            self.requests.append(Request(body, payload))
            return payload, names

        message_relay.to_codex = record
        self._app = build_app(auth_dir, httpx.MockTransport(FakeBackend()))
        # "asgi3": uvicorn does not recognize a bound method by itself.
        self._server = uvicorn.Server(uvicorn.Config(self._serve, host="127.0.0.1", port=PORT, interface="asgi3",
                                                     log_level="critical"))
        self._task: asyncio.Task | None = None

    async def _serve(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            self.paths.append(scope["path"])
        await self._app(scope, receive, send)

    async def __aenter__(self) -> "BridgeUnderTest":
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", PORT)) == 0:
                raise SystemExit(f"Port {PORT} is taken. The check needs it.")
        self._task = asyncio.create_task(self._server.serve())
        while not self._server.started:
            if self._task.done():
                self._task.result()
                raise SystemExit("The test bridge did not start.")
            await asyncio.sleep(0.05)
        return self

    async def __aexit__(self, *error) -> None:
        self._server.should_exit = True
        await self._task


def prepare(sandbox: Path) -> None:
    """A login file with made-up tokens and a model list with a known window."""
    auth = sandbox / "auth"
    auth.mkdir()
    claims = base64.urlsafe_b64encode(json.dumps({"exp": time.time() + 3600}).encode()).decode().rstrip("=")
    (auth / "auth.json").write_text(json.dumps({"tokens": {
        "access_token": f"h.{claims}.s", "refresh_token": "fake", "account_id": "fake"}}), encoding="utf-8")
    models = [{"slug": slug, "context_window": WINDOW, "effective_context_window_percent": 100}
              for slug in sorted(set(load_tiers().values()))]
    (auth / "models_cache.json").write_text(json.dumps({"models": models}), encoding="utf-8")
