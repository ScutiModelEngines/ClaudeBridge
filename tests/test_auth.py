import asyncio
import json
from urllib.parse import parse_qs

import httpx
import pytest

from src.auth import AuthStore
from src.errors import BridgeError
from tests.helpers import token, write_auth


def store(tmp_path, handler):
    return AuthStore(tmp_path, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def never(request):
    raise AssertionError("no refresh expected")


def test_fresh_token_is_not_refreshed(tmp_path):
    access = token(3600)
    write_auth(tmp_path, access)
    result = asyncio.run(store(tmp_path, never).credentials())
    assert (result.access_token, result.account_id) == (access, "acc")


def test_expiring_token_is_refreshed_once_for_parallel_callers(tmp_path):
    write_auth(tmp_path, token(10))
    fresh, calls = token(3600, "new"), []

    def handler(request):
        calls.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": fresh, "refresh_token": "r2"})

    async def run():
        auth = store(tmp_path, handler)
        return await asyncio.gather(*(auth.credentials() for _ in range(5)))

    assert {c.access_token for c in asyncio.run(run())} == {fresh}
    assert len(calls) == 1 and calls[0]["refresh_token"] == ["r1"] and calls[0]["grant_type"] == ["refresh_token"]
    saved = json.loads((tmp_path / "auth.json").read_text())
    assert saved["tokens"] == {"access_token": fresh, "refresh_token": "r2", "account_id": "acc"}
    assert saved["extra"] == 1 and saved["auth_mode"] == "chatgpt" and saved["last_refresh"].endswith("Z")


def test_rejected_token_is_refreshed(tmp_path):
    access = token(3600)
    write_auth(tmp_path, access)
    handler = lambda request: httpx.Response(200, json={"access_token": "next"})
    assert asyncio.run(store(tmp_path, handler).credentials(rejected=access)).access_token == "next"


@pytest.mark.parametrize("response,status", [(httpx.Response(401), 401), (httpx.Response(500), 502),
                                             (httpx.Response(200, json={}), 502)])
def test_failed_refresh_leaves_file_unchanged(tmp_path, response, status):
    write_auth(tmp_path, token(10))
    before = (tmp_path / "auth.json").read_bytes()
    with pytest.raises(BridgeError) as error:
        asyncio.run(store(tmp_path, lambda request: response).credentials())
    assert error.value.status == status
    assert (tmp_path / "auth.json").read_bytes() == before


def test_missing_login_names_setup_bat(tmp_path):
    with pytest.raises(BridgeError, match="setup.bat"):
        asyncio.run(store(tmp_path, never).credentials())
