"""Fakes and builders the web UI tests share."""
import asyncio
import json

import httpx

from src.app import build_app

CONTEXT = ("## Context Usage\n\n**Model:** gpt-6.1-terra  \n**Tokens:** 61.5k / 200k (31%)\n\n"
           "### Estimated usage by category\n\n| Category | Tokens | Percentage |\n|----------|--------|------------|\n"
           "| System prompt | 6.1k | 3.0% |\n| Messages | 17,400 | 8.7% |\n")
PERMISSION = {"type": "control_request", "request_id": "r1", "request": {
    "subtype": "can_use_tool", "tool_name": "PowerShell", "input": {"command": "echo spike"},
    "description": "Run it", "permission_suggestions": [{"type": "addRules"}]}}


class FakeStdin:
    def __init__(self):
        self.lines = []

    def write(self, data):
        self.lines.append(json.loads(data))

    async def drain(self):
        pass


class FakeStdout(asyncio.StreamReader):
    fed = asked = 0

    async def readline(self):
        self.asked += 1
        return await super().readline()


class FakeProcess:
    def __init__(self):
        self.stdin, self.stdout = FakeStdin(), FakeStdout()
        self.returncode, self.done = None, asyncio.Event()

    def feed(self, *objects):
        for obj in objects:
            self.stdout.fed += 1
            self.stdout.feed_data(json.dumps(obj).encode() + b"\n")

    def kill(self):
        self.returncode = -9
        self.stdout.feed_eof()
        self.done.set()

    async def wait(self):
        await self.done.wait()
        return self.returncode


async def settle(manager, process):
    """Wait until the runner has handled every fed line (it asks for the next one) and sent what was queued."""
    def busy():
        return process.stdout.asked <= process.stdout.fed or any(
            active.draining and not active.draining.done() for active in manager._sessions.values())

    async with asyncio.timeout(10):
        while busy():
            await asyncio.sleep(0.001)


def ui_request(tmp_path, method, path, **kwargs):
    app = build_app(tmp_path, httpx.MockTransport(lambda request: httpx.Response(500)))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:29654") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(run())


def task_call(tool_id, name, **tool_input):
    return {"type": "assistant", "message": {"id": tool_id, "content": [
        {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}]}}


def task_result(tool_id, content="", *, error=False, **output):
    return {"type": "user", "tool_use_result": output, "message": {"content": [
        {"type": "tool_result", "tool_use_id": tool_id, "content": content, "is_error": error}]}}


def saved_row(kind, uuid, parent, text=None):
    row = {"type": kind, "uuid": uuid, "parentUuid": parent}
    if text is not None:
        row["message"] = {"content": [{"type": "text", "text": text}]}
    return row
