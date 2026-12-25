"""Claude Code in a sandbox, with the parts of asyncio's Process that a session uses."""
from __future__ import annotations

import asyncio
import json
import logging

from src.ui.child_process import kill
from src.ui.sandbox.frames import DROP, EXIT, OUT, REQUEST, STDIN, TRANSCRIPT, pack, read_frame, split
from src.ui.sandbox.model_relay import ModelRelay
from src.ui.sandbox.transcript_copy import TranscriptCopy

_LOG = logging.getLogger(__name__)
_LOST = 255  # as ssh reports a lost connection


class _Input:
    def __init__(self, stream: asyncio.StreamWriter) -> None:
        self._stream = stream

    def write(self, data: bytes) -> None:
        self._stream.write(pack(STDIN, data))

    async def drain(self) -> None:
        await self._stream.drain()


class SandboxProcess:
    def __init__(self, connection: asyncio.subprocess.Process, relay: ModelRelay | None, copy: TranscriptCopy) -> None:
        self.stdin = _Input(connection.stdin)
        self.stdout = asyncio.StreamReader(limit=16 * 1024 * 1024)
        self.returncode: int | None = None
        self._connection = connection
        self._relay = relay
        self._copy = copy
        self._ended = asyncio.Event()
        self._tasks = [asyncio.create_task(self._pump()), asyncio.create_task(self._discard_errors())]

    def kill(self) -> None:
        kill(self._connection)

    async def wait(self) -> int:
        await self._ended.wait()
        return self.returncode

    async def _discard_errors(self) -> None:
        while await self._connection.stderr.read(65536):
            pass

    async def _pump(self) -> None:
        code = _LOST
        try:
            while (frame := await read_frame(self._connection.stdout)) is not None:
                kind, channel, payload = frame
                if kind == OUT:
                    self.stdout.feed_data(payload)
                elif kind == TRANSCRIPT:
                    await self._save(payload)
                elif kind == REQUEST and self._relay:
                    self._relay.request(channel, payload)
                elif kind == DROP and self._relay:
                    self._relay.drop(channel)
                elif kind == EXIT:
                    code = json.loads(payload).get("code")
                    code = code if type(code) is int else _LOST
                    break
        except (OSError, ValueError, AttributeError):
            pass
        finally:
            kill(self._connection)
            if self._relay:
                await self._relay.close()
            self.returncode = code
            self.stdout.feed_eof()
            self._ended.set()

    async def _save(self, payload: bytes) -> None:
        try:
            await asyncio.to_thread(self._copy.add, *split(payload))
        except (OSError, ValueError) as error:
            _LOG.warning("sandbox conversation not copied: %s", type(error).__name__)
