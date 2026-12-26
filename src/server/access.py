"""Who may use the server version: Claude Code inside the container as before, a browser only when it is signed in."""
from __future__ import annotations

import ipaddress
from pathlib import Path
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from src.errors import BridgeError
from src.local_only import LocalOnly
from src.server.accounts import SESSION_SECONDS, Accounts
from src.ui.request_fields import json_body, text_field

COOKIE = "claudebridge_session"
SIGN_IN = "/web/sign-in"
SIGN_OUT = "/web/api/sign-out"
PASSWORD = "/web/api/password"
_PAGE = Path(__file__).with_name("sign_in.html")
_HEADERS = [(b"content-security-policy", b"frame-ancestors 'self'"), (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"same-origin")]


def _is_loopback(client: tuple | None) -> bool:
    try:
        return client is not None and ipaddress.ip_address(client[0]).is_loopback
    except ValueError:
        return False


class ServerAccess:
    def __init__(self, app, accounts: Accounts) -> None:
        self._app = app
        self._local = LocalOnly(app)
        self._accounts = accounts

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self._app(scope, receive, send)
        if _is_loopback(scope.get("client")):
            return await self._local(scope, receive, send)

        request = Request(scope, receive)
        try:
            answer = await self._answer(request)
        except BridgeError as error:
            answer = JSONResponse(error.body(), error.status, headers={"cache-control": "no-store"})
        events = ended = False

        async def guarded(message) -> None:
            nonlocal events, ended
            if ended:
                return
            if message["type"] == "http.response.start":
                headers = message.get("headers", [])
                events = any(name.lower() == b"content-type" and value.startswith(b"text/event-stream") for name, value in headers)
                message = {**message, "headers": [*headers, *_HEADERS]}
            elif events and not self._accounts.signed_in(request.cookies.get(COOKIE)):
                # An open chat must not go on after its browser is signed out.
                ended = True
                message = {"type": "http.response.body", "body": b"", "more_body": False}
            await send(message)

        await (answer or self._app)(scope, receive, guarded)

    async def _answer(self, request: Request) -> Response | None:
        """The answer to a request that goes no further, or None to let it in."""
        path = request.url.path
        if path == "/health":
            return JSONResponse({"status": "ok"})
        if path == "/":
            return RedirectResponse("web/")
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise BridgeError(403, "Requests from another site are not allowed.")
        # The model addresses spend the owner's plan: only Claude Code in the container uses them.
        if not path.startswith("/web"):
            raise BridgeError(404, "Not found.")
        if path == SIGN_IN:
            return await self._sign_in(request)
        token = request.cookies.get(COOKIE)
        if self._accounts.signed_in(token):
            if request.method == "POST" and path in (SIGN_OUT, PASSWORD):
                return await self._change_access(request, path, token)
            return None
        if path in ("/web", "/web/") and request.method == "GET":
            return RedirectResponse(SIGN_IN, headers={"cache-control": "no-store"})
        return JSONResponse(BridgeError(401, "Sign in first.").body(), 401,
                            headers={"x-bridge-sign-in": "1", "cache-control": "no-store"})

    async def _sign_in(self, request: Request) -> Response:
        if request.method == "GET":
            first = "" if self._accounts.has_password else " data-first"
            return HTMLResponse(_PAGE.read_text(encoding="utf-8").replace("<body>", f"<body{first}>"),
                                headers={"cache-control": "no-store"})
        self._require_ui(request)
        body = await json_body(request, {"password", "code"})
        password = text_field("password", body.get("password"))
        token = await (self._accounts.set_first_password(text_field("code", body["code"]), password) if "code" in body
                       else self._accounts.sign_in(password))
        return self._signed_in(request, token)

    async def _change_access(self, request: Request, path: str, token: str) -> Response:
        self._require_ui(request)
        if path == SIGN_OUT:
            await self._accounts.sign_out(token)
            response = Response(status_code=204)
            response.delete_cookie(COOKIE, path="/web")
            return response
        body = await json_body(request, {"current", "password"})
        return self._signed_in(request, await self._accounts.change_password(
            text_field("current", body.get("current")), text_field("password", body.get("password"))))

    @staticmethod
    def _require_ui(request: Request) -> None:
        if request.method != "POST" or request.headers.get("x-bridge-ui") != "1":
            raise BridgeError(403, "The X-Bridge-UI header is required.")

    @staticmethod
    def _signed_in(request: Request, token: str) -> Response:
        response = Response(status_code=204)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path="/web", httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
        return response
