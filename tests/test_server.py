"""The server version: sign-in, who may call what, and the keys that move there."""
import asyncio
import json

import httpx
import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import PlainTextResponse, StreamingResponse
from starlette.routing import Route

from src import key_file
from src.errors import BridgeError
from src.server import accounts as accounts_module
from src.server.access import COOKIE, ServerAccess
from src.server.accounts import Accounts
from src.server.folders import listing
from tools import server_data

HOST = "http://server.local:29654"
PASSWORD = "a long password"
UI = {"x-bridge-ui": "1"}


def client(folder, address="192.168.1.9", base=HOST):
    accounts = Accounts(folder)

    async def reached(request):
        return PlainTextResponse("reached")

    app = Starlette(routes=[Route(path, reached, methods=["GET", "POST"])
                            for path in ("/web/", "/web/api/sessions", "/v1/messages", "/freemodels/route", "/health")],
                    middleware=[Middleware(ServerAccess, accounts=accounts)])
    transport = httpx.ASGITransport(app=app, client=(address, 5000))
    return accounts, httpx.AsyncClient(transport=transport, base_url=base)


async def post(http, **body):
    return await http.post("/web/sign-in", json=body, headers=UI)


def test_other_devices_reach_the_page_only_after_sign_in(tmp_path):
    async def run():
        accounts, http = client(tmp_path)
        assert (await http.get("/web/")).headers["location"] == "/web/sign-in"
        assert "<body data-first>" in (await http.get("/web/sign-in")).text
        refused = await http.get("/web/api/sessions")
        assert (refused.status_code, refused.headers["x-bridge-sign-in"]) == (401, "1")
        assert (await http.get("/health")).json() == {"status": "ok"}

        assert (await post(http, code="wrong", password=PASSWORD)).status_code == 401
        assert (await post(http, code=accounts.setup_code, password="short")).status_code == 400
        done = await post(http, code=accounts.setup_code, password=PASSWORD)
        assert done.status_code == 204 and "httponly" in done.headers["set-cookie"].lower()
        assert (await http.get("/web/api/sessions")).text == "reached"
        # The model addresses stay closed even to a signed-in browser.
        for path in ("/v1/messages", "/freemodels/route"):
            assert (await http.get(path)).status_code == 404
        foreign = await http.get("/web/api/sessions", headers={"origin": "http://evil.example"})
        assert foreign.status_code == 403
        assert (await post(http, code="", password=PASSWORD)).status_code == 409

        # A restart keeps the password and the signed-in browser, and stores neither in plain text.
        again, other = client(tmp_path)
        assert again.setup_code is None
        assert again.signed_in(http.cookies[COOKIE]) and not again.signed_in("guess")
        text = (tmp_path / "server-access.json").read_text()
        assert PASSWORD not in text and http.cookies[COOKIE] not in text
        assert (await post(other, password="not the password")).status_code == 401
        assert (await post(other, password=PASSWORD)).status_code == 204
    asyncio.run(run())


def test_guessing_is_stopped_and_an_old_session_ends(tmp_path, monkeypatch):
    async def run():
        accounts, http = client(tmp_path)
        token = await accounts.set_first_password(accounts.setup_code, PASSWORD)
        for _ in range(5):
            assert (await post(http, password="wrong password")).status_code == 401
        assert (await post(http, password=PASSWORD)).status_code == 429
        assert accounts.signed_in(token)
        monkeypatch.setattr(accounts_module.time, "time", lambda: 9e12)
        assert not accounts.signed_in(token)
    asyncio.run(run())


def test_a_new_password_or_a_sign_out_ends_the_other_sign_ins(tmp_path):
    async def run():
        accounts, http = client(tmp_path)
        lost_phone = await accounts.set_first_password(accounts.setup_code, PASSWORD)
        assert (await post(http, password=PASSWORD)).status_code == 204

        async def change(**body):
            return (await http.post("/web/api/password", json=body, headers=UI)).status_code

        new = "another long password"
        assert await change(current="wrong password", password=new) == 401
        assert await change(current=PASSWORD, password="short") == 400
        assert accounts.signed_in(lost_phone)
        assert (await http.post("/web/api/password", json={"current": PASSWORD, "password": new})).status_code == 403
        assert await change(current=PASSWORD, password=new) == 204
        assert not accounts.signed_in(lost_phone)
        assert (await http.get("/web/api/sessions")).text == "reached"

        token = http.cookies[COOKIE]
        assert (await http.post("/web/api/sign-out")).status_code == 403
        assert (await http.post("/web/api/sign-out", headers=UI)).status_code == 204
        assert COOKIE not in http.cookies and not Accounts(tmp_path).signed_in(token)
        assert await change(current=new, password=PASSWORD) == 401
        assert (await post(http, password=PASSWORD)).status_code == 401
        assert (await post(http, password=new)).status_code == 204
    asyncio.run(run())


def test_a_sign_out_ends_an_open_chat(tmp_path):
    async def run():
        accounts = Accounts(tmp_path)
        token = await accounts.set_first_password(accounts.setup_code, PASSWORD)
        closed = False

        async def events():
            nonlocal closed
            try:
                yield "data: before\n\n"
                await accounts.sign_out(token)
                while True:
                    yield "data: after\n\n"
                    await asyncio.sleep(0)
            finally:
                closed = True

        async def feed(request):
            return StreamingResponse(events(), media_type="text/event-stream")

        app = Starlette(routes=[Route("/web/events", feed)], middleware=[Middleware(ServerAccess, accounts=accounts)])
        transport = httpx.ASGITransport(app=app, client=("192.168.1.9", 5000))
        async with httpx.AsyncClient(transport=transport, base_url=HOST, cookies={COOKIE: token}) as http:
            answer = await asyncio.wait_for(http.get("/web/events"), 5)
        assert answer.text == "data: before\n\n" and closed
    asyncio.run(run())


def test_calls_inside_the_container_keep_the_local_rule(tmp_path):
    async def run():
        _, http = client(tmp_path, "127.0.0.1", "http://127.0.0.1:29654")
        assert (await http.post("/v1/messages")).text == "reached"
        assert (await http.get("/v1/messages", headers={"origin": "http://evil.example"})).status_code == 403
        _, foreign = client(tmp_path, "127.0.0.1")
        assert (await foreign.get("/v1/messages")).status_code == 403
    asyncio.run(run())


def test_a_damaged_password_file_does_not_open_the_first_password_page(tmp_path):
    (tmp_path / "server-access.json").write_text("{}")
    with pytest.raises(ValueError):
        Accounts(tmp_path)


def test_key_file_locks_and_never_replaces_its_key(tmp_path):
    first = key_file.protect("one", tmp_path)
    second = key_file.protect("two", tmp_path)
    assert "one" not in first
    assert [key_file.unprotect(token, tmp_path) for token in (first, second)] == ["one", "two"]
    (tmp_path / key_file.NAME).write_bytes(b"damaged")
    assert key_file.unprotect(first, tmp_path) is None and key_file.protect("three", tmp_path) is None


def test_moved_keys_are_locked_again_and_only_known_providers_go(tmp_path, monkeypatch):
    monkeypatch.setattr(server_data, "unprotect", lambda token: {"locked": "sk-plain"}.get(token))
    routers, lost = server_data.packed_routers({
        "freemodels": {"url": "http://server.local:29659", "key": "locked", "window": 5},
        "deepseek": {"key": "from another PC"}, "omniroute": {"key": "locked"}}, tmp_path)
    assert set(routers) == {"freemodels", "deepseek"} and lost == ["deepseek"]
    assert "sk-plain" not in json.dumps(routers)
    assert key_file.unprotect(routers["freemodels"].pop("key"), tmp_path) == "sk-plain"
    assert routers == {"freemodels": {"url": "http://server.local:29659", "window": 5}, "deepseek": {}}


def test_the_folder_picker_stays_inside_the_projects_folder(tmp_path):
    root = tmp_path / "projects"
    (root / "app" / "src").mkdir(parents=True)
    (root / ".hidden").mkdir()
    (tmp_path / "other").mkdir()
    top = listing("", root=root)
    assert top["parent"] is None and [folder["name"] for folder in top["folders"]] == ["app"]
    assert listing(str(root / "app"), root=root)["parent"] == top["path"]
    for outside in (str(tmp_path / "other"), str(root / ".." / "other"), str(root / "missing")):
        assert listing(outside, root=root) == top
    assert listing("", "new", root=root)["path"] == f"{top['path']}/new"
    for name, status in (("new", 409), ("../other2", 400), ("a\\b", 400), (".git", 400)):
        with pytest.raises(BridgeError) as refused:
            listing("", name, root=root)
        assert refused.value.status == status
