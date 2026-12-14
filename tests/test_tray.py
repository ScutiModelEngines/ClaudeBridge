"""Check that only a request from the tray's pipe stops the bridge."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from src import tray


@pytest.mark.parametrize("request_stop", [True, False])
def test_tray_lifecycle(monkeypatch, request_stop):
    async def run():
        stop_bridge = AsyncMock()
        stdout = asyncio.StreamReader()
        if request_stop:
            stdout.feed_data(b"stop\r\n")
        process = Mock(
            stdin=Mock(close=Mock(side_effect=stdout.feed_eof)),
            stdout=stdout,
            wait=AsyncMock(return_value=0),
        )
        launch = AsyncMock(return_value=process)

        monkeypatch.setattr(tray.asyncio, "create_subprocess_exec", launch)
        async with tray.windows_tray(29904, stop_bridge):
            process.stdin.close.assert_not_called()
        assert launch.await_args.args[-2:] == ("-Port", "29904")
        process.stdin.close.assert_called_once()
        process.wait.assert_awaited_once()
        assert stop_bridge.await_count == int(request_stop)

    asyncio.run(run())
