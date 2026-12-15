"""Local web UI routes and the resumable session event stream."""
from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, AsyncIterator, Awaitable, TypeVar
from urllib.parse import urlparse

import anyio
import httpx
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import BaseRoute, Mount, Route
from starlette.staticfiles import StaticFiles

from src.app import _read_body
from src.errors import BridgeError
from src.providers import api_providers, delete, saved, save
from src.tiers import ROOT, load_tiers
from src.auth import AuthStore
from src.ui.runner import _API, _API_TABLE, _ROUTERS, PROVIDERS
from src.ui.store import DEFAULT_SETTINGS, Store
from src.mcp_servers.catalog import set_enabled, states
from src.mcp_servers.router_settings import bridge_dir

if TYPE_CHECKING:
    from src.ui.runner import Session, SessionManager

PROVIDER_LABELS = {"codex": "Codex", "claude": "Claude", "freellmapi": "FreeLLMAPI", "omniroute": "OmniRoute",
                   **{provider_id: entry["name"] for provider_id, entry in _API_TABLE.items()}}
MODELS = ("haiku", "sonnet", "opus", "fable")
TIER_NAMES = {"haiku": "Light", "sonnet": "Standard", "opus": "Heavy", "fable": "Extreme"}
PLAIN_MODELS = ("haiku", "sonnet", "opus")
CHOICES = {
    "provider": PROVIDERS,
    "model": MODELS,
    "effort": ("low", "medium", "high", "xhigh", "max"),
    "permission_mode": ("default", "acceptEdits", "plan", "bypassPermissions"),
    "behavior": ("allow", "deny"),
}
CREATE_FIELDS = {"cwd", "provider", "model", "effort", "permission_mode"}
UPDATE_FIELDS = {"title", "provider", "model", "effort", "permission_mode", "auto"}
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # the bridge is hidden: a child console would flash
NO_STORE = {"cache-control": "no-store"}
T = TypeVar("T")


class RequireUIHeader:
    """Require a header that cross-origin HTML forms cannot set."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] in MUTATING_METHODS:
            if dict(scope["headers"]).get(b"x-bridge-ui") != b"1":
                error = BridgeError(403, "The X-Bridge-UI header is required.")
                await JSONResponse(error.body(), error.status)(scope, receive, send)
                return
        await self.app(scope, receive, send)


class UIStaticFiles(StaticFiles):
    async def check_config(self) -> None:
        """Allow the bridge to run before the web files are installed."""

    async def get_response(self, path: str, scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            response = PlainTextResponse("ClaudeBridge web UI file not found.", status_code=404)
        response.headers.update(NO_STORE)
        return response


class EventResponse(StreamingResponse):
    """Stop and close the event iterator when either side disconnects."""

    def __init__(self, events: AsyncIterator[dict]) -> None:
        self.events = events
        super().__init__(_event_frames(events), media_type="text/event-stream", headers=NO_STORE)

    async def __call__(self, scope, receive, send) -> None:
        try:
            async with anyio.create_task_group() as group:
                async def stream() -> None:
                    try:
                        await self.stream_response(send)
                    except OSError:
                        pass  # ASGI servers can report a closed connection while sending.
                    finally:
                        group.cancel_scope.cancel()

                group.start_soon(stream)
                await self.listen_for_disconnect(receive)
                group.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    await self.body_iterator.aclose()
                finally:
                    close = getattr(self.events, "aclose", None)
                    if close is not None:
                        await close()


async def _event_frames(events: AsyncIterator[dict]) -> AsyncIterator[bytes]:
    loop = asyncio.get_running_loop()
    next_ping = loop.time() + 15
    pending = None
    try:
        while True:
            pending = pending or asyncio.ensure_future(anext(events))
            ready, _ = await asyncio.wait({pending}, timeout=max(0, next_ping - loop.time()))
            if loop.time() >= next_ping:
                next_ping = loop.time() + 15
                yield b": ping\n\n"
            if ready:
                finished, pending = pending, None
                try:
                    event = finished.result()
                except StopAsyncIteration:
                    return
                yield f"id: {event['seq']}\ndata: {json.dumps(event)}\n\n".encode()
    finally:
        if pending is not None:
            with anyio.CancelScope(shield=True):
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)


async def _body(request: Request, allowed: set[str]) -> dict:
    try:
        body = await _read_body(request)
    except RecursionError:
        raise BridgeError(400, "The request body is nested too deeply.") from None
    if not isinstance(body, dict) or body.keys() - allowed:
        raise BridgeError(400, "Expected a JSON object with supported fields.")
    return body


_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_MAX_ATTACHMENTS, _MAX_IMAGE, _MAX_TEXT = 5, 5_000_000, 200_000


def _attachments(items: object) -> list[dict]:
    """Content blocks for what the user attached: a picture as base64 data, a text file written out in a code fence.
    Each item is {name, type, data} (a picture) or {name, text}."""
    if not isinstance(items, list) or len(items) > _MAX_ATTACHMENTS:
        raise BridgeError(400, f"Expected at most {_MAX_ATTACHMENTS} attachments.")
    result = []
    for item in items:
        if not isinstance(item, dict) or item.keys() - {"name", "type", "data", "text"}:
            raise BridgeError(400, "Invalid attachment.")
        name = _text("name", item.get("name"))[:200] or "file"
        if "data" in item:
            kind, data = _text("type", item.get("type")), _text("data", item["data"])
            if kind not in _IMAGE_TYPES or len(data) > _MAX_IMAGE * 4 // 3 + 4:
                raise BridgeError(400, f"{name}: unsupported or too large picture.")
            result.append({"name": name, "block": {"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}}})
        else:
            text = _text("text", item.get("text"))
            if len(text) > _MAX_TEXT:
                raise BridgeError(400, f"{name}: the file is too large.")
            result.append({"name": name, "block": {"type": "text", "text": f"File {name}:\n```\n{text}\n```"}})
    return result


def _text(field: str, value: object) -> str:
    if not isinstance(value, str):
        raise BridgeError(400, f"{field} must be a string.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise BridgeError(400, f"{field} must contain valid Unicode.") from None
    if field in CHOICES and value not in CHOICES[field]:
        raise BridgeError(400, f"Unsupported {field}.")
    return value


async def _cwd(value: object, *, allow_empty: bool = False) -> str:
    cwd = _text("cwd", value)
    if allow_empty and cwd == "":
        return cwd
    try:
        exists = cwd.strip() and "\0" not in cwd and await asyncio.to_thread(Path(cwd).is_dir)
    except OSError:
        exists = False
    if not exists:
        raise BridgeError(400, "cwd must be an existing directory.")
    return cwd


def _api_tier_ids(spec: dict) -> tuple[str, ...]:
    """The tier ids of an API provider, from its providers.json entry."""
    return tuple(tier for tier in MODELS if tier in spec)


def _api_is_plain(provider: str) -> bool:
    """An API provider without tier ids shows the plain model ids, like claude."""
    spec = _API_TABLE.get(provider)
    return spec is not None and not _api_tier_ids(spec)


def _tier_models(provider: str) -> dict[str, str]:
    """Tier to model id of one provider: the saved choice first, the table default behind it. Blocking. Reads no key."""
    if provider == "codex":
        return load_tiers()
    saved = _router_settings(provider)
    tiers = {tier: saved[tier] for tier in MODELS if isinstance(saved.get(tier), str)}
    spec = _API_TABLE.get(provider)
    if spec:
        for tier in MODELS:
            default = spec.get(tier)
            if tier not in tiers and isinstance(default, str):
                tiers[tier] = default
    return tiers


def _auth_dir() -> Path:
    return Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-bridge")


def _router_settings(provider: str) -> dict:
    """The saved router entry (it holds an encrypted key: callers read only the url and the tier ids)."""
    try:
        saved = json.loads((_auth_dir() / "routers.json").read_bytes().decode("utf-8-sig"))[provider]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _provider_models(provider: str) -> tuple[tuple[str, ...], dict[str, str]]:
    """Model ids and their labels. Claude and API providers without tier ids keep their own names;
    the others show the tier and the model behind it."""
    if provider == "claude" or _api_is_plain(provider):
        return PLAIN_MODELS, {model: model.title() for model in PLAIN_MODELS}
    tiers = _tier_models(provider)
    labels = {model: TIER_NAMES[model] + (f" · {tiers[model]}" if model in tiers else "") for model in MODELS}
    return MODELS, labels


_TIER_ID = re.compile(r"^[^\s\x00-\x1f\x7f]+$")


def _api_url(value: object) -> str:
    """The address of an API provider: https only, http for localhost or 127.0.0.1, no credentials,
    query or fragment, without a trailing "/" or "/v1"."""
    text = _text("url", value).strip()
    try:
        parsed = urlparse(text)
    except ValueError:
        raise BridgeError(400, "url must be a valid address.") from None
    host = parsed.hostname or ""
    if parsed.scheme not in ("http", "https") or not host:
        raise BridgeError(400, "url must be an http or https address.")
    if parsed.scheme == "http" and host not in ("localhost", "127.0.0.1"):
        raise BridgeError(400, "url must use https outside localhost.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise BridgeError(400, "url must not carry credentials, a query, or a fragment.")
    url = parsed.geturl().rstrip("/")
    if url.endswith("/v1"):
        url = url[: -len("/v1")]
    return url


def _key_row(provider_id: str, spec: dict, entry: dict) -> dict:
    """One /keys row: the saved value when it has one, else the table value."""
    row: dict = {"id": provider_id, "name": spec["name"], "has_key": bool(entry.get("key")),
                 "tiers": bool(_api_tier_ids(spec))}
    for field in ("url", *MODELS, "window"):
        row[field] = entry.get(field) or spec.get(field)
    return row


async def _default_folder() -> str:
    """The folder cli.bat offers (.defaultfolder), when it still exists."""
    def read() -> str:
        try:
            folder = (ROOT / ".defaultfolder").read_text(encoding="utf-8-sig").strip()
            return folder if folder and "\0" not in folder and Path(folder).is_dir() else ""
        except (OSError, ValueError):
            return ""
    return await asyncio.to_thread(read)


def _head(path: Path) -> tuple[str | None, str | None]:
    """Folder and first user message of a Claude Code conversation file. Reads only its first 64 KB."""
    cwd = title = None
    with path.open("rb") as file:
        lines = file.read(65536).split(b"\n")[:80]
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        cwd = cwd or (row.get("cwd") if isinstance(row.get("cwd"), str) else None)
        message = row.get("message")
        if not title and row.get("type") == "user" and isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, list):
                content = next((part.get("text") for part in content
                                if isinstance(part, dict) and part.get("type") == "text"), None)
            # Text that starts with "<" is a command notice, not what the user typed.
            if isinstance(content, str) and content.strip() and not content.lstrip().startswith("<"):
                title = " ".join(content.split())[:80]
    return cwd, title


def _tail_rows(path: Path) -> list[dict]:
    """The rows in the last 128 KB of a conversation file, newest first. Blocking."""
    with path.open("rb") as file:
        end = file.seek(0, 2)
        file.seek(max(0, end - 131072))
        lines = file.read().split(b"\n")
    rows = []
    for line in reversed(lines[1:] if end > 131072 else lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


# As cli.bat's list does: a name from /rename, else Claude Code's own title, else the last prompt.
_TITLE_KEYS = (("custom-title", "customTitle"), ("ai-title", "aiTitle"), ("last-prompt", "lastPrompt"))


def _tail_title(rows: list[dict]) -> str | None:
    for kind, key in _TITLE_KEYS:
        for row in rows:
            if row.get("type") == kind and isinstance(row.get(key), str):
                text = re.sub(r"[\x00-\x20\x7f-\x9f]+", " ", row[key]).strip()
                if text:
                    return text[:67] + "..." if len(text) > 70 else text
    return None


_ORIGINS = {"FreeLLMAPI": "freellmapi", "OmniRoute": "omniroute",
            **{entry["name"]: provider_id for provider_id, entry in _API_TABLE.items()}}


def _origin(path: Path) -> str | None:
    """The router a conversation started on, from the record cli.bat keeps next to it."""
    try:
        name = (path.with_suffix("") / "ccb-providers" / "origin").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return _ORIGINS.get(name)


_MEDIA_SUFFIXES = {"png", "jpg", "jpeg", "webp", "gif", "wav", "mp3", "ogg", "flac", "m4a", "aac", "mp4", "webm"}
_MEDIA_TYPES = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    "webp": "image/webp", "gif": "image/gif",
    "wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg",
    "flac": "audio/flac", "m4a": "audio/mp4", "aac": "audio/aac",
    "mp4": "video/mp4", "webm": "video/webm",
}


def _media_file(name: str) -> Path | None:
    """A plain file name with an allowed media suffix under the bridge dir; None when it is unsafe to serve."""
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    if "." not in name:
        return None
    suffix = name.rsplit(".", 1)[-1].lower()
    if suffix not in _MEDIA_SUFFIXES:
        return None
    return bridge_dir() / "media" / name


_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def _claude(name: str) -> Path:
    """A folder of Claude Code's own data: its saved conversations or its running-session records."""
    return Path.home() / ".claude" / name


def _resume_info(session_id: str) -> dict | None:
    """What a saved conversation used last: folder, model, permission mode and router. Blocking."""
    for path in _claude("projects").glob(f"*/{session_id}.jsonl"):
        cwd, _ = _head(path)
        model = mode = None
        for row in _tail_rows(path):
            message = row.get("message")
            if model is None and row.get("type") == "assistant" and isinstance(message, dict) and isinstance(message.get("model"), str):
                model = message["model"]
            if mode is None and isinstance(row.get("permissionMode"), str):
                mode = row["permissionMode"]
        return {"cwd": cwd, "model": model, "permission_mode": mode, "origin": _origin(path)}
    return None


def saved_history(session_id: str) -> list[dict]:
    """The saved conversation rows in transcript order. Blocking."""
    for path in _claude("projects").glob(f"*/{session_id}.jsonl"):
        rows = []
        with path.open("rb") as file:
            for line in file:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
        return rows
    return []


def _guess_provider(model: str | None) -> tuple[str | None, str | None]:
    """Provider and tier that a model id belongs to, from the saved tier lists. (None, None) when unknown."""
    if not model:
        return None, None
    for provider in (*_ROUTERS, *_API):
        for tier, known in _tier_models(provider).items():
            if known == model:
                return provider, tier
    codex = load_tiers()
    for tier in MODELS:
        if codex.get(tier) == model:
            return "codex", tier
    if model.startswith("gpt-"):
        return "codex", None
    for tier in PLAIN_MODELS:
        if tier in model:
            return "claude", tier
    return None, None


def _infer_provider(info: dict) -> tuple[str | None, str | None]:
    """Provider and tier of a conversation. The router record cli.bat keeps wins over the model id."""
    if info["origin"]:
        tiers = _tier_models(info["origin"])
        return info["origin"], next((tier for tier in MODELS if tiers.get(tier) == info["model"]), None)
    return _guess_provider(info["model"])


def _codex_ready() -> bool:
    return AuthStore(_auth_dir(), None).logged_in()


async def _usable(provider: str) -> bool:
    """Claude always. Codex when the bridge is logged in. A router or API provider when it has a saved
    key and answers at its address, an API provider within 5 seconds."""
    if provider == "claude":
        return True
    if provider == "codex":
        return await asyncio.to_thread(_codex_ready)
    saved = await asyncio.to_thread(_router_settings, provider)
    if not saved.get("key") or not isinstance(saved.get("url"), str) or not saved.get("url"):
        return False
    try:
        timeout = 5.0 if provider in _API else 1.5
        async with httpx.AsyncClient(timeout=timeout) as client:
            await client.get(saved["url"])  # any answer, even a refusal, means the address is up
    except (httpx.HTTPError, ValueError):
        return False
    return True


def _bridge_started(path: Path) -> bool:
    """Whether a conversation started on the bridge, on any of its providers, as cli.bat's list decides: a router
    origin record, else a GPT model giving the first answer. Plain Claude conversations are not. Blocking."""
    if _origin(path) is not None:
        return True
    with path.open("rb") as stream:
        for raw in stream:
            if b'"type":"assistant"' in raw:
                found = re.search(rb'"model":"([^"]+)"', raw)
                if found and found.group(1) != b"<synthetic>":
                    return found.group(1).startswith(b"gpt-")
    return False


def _last_message_time(rows: list[dict], fallback: float) -> float:
    """When the newest request or response of a conversation was written. Claude Code also rewrites titles and
    other rows on open, which touch the file without anyone talking, so the file time alone misleads."""
    for row in rows:  # newest first
        if row.get("type") in ("user", "assistant") and isinstance(row.get("timestamp"), str):
            try:
                return datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
    return fallback


def _history(known: set[str], limit: int = 30) -> list[dict]:
    """The newest bridge conversations Claude Code saved on disk (cli.bat tabs), minus those the UI already has.
    Blocking."""
    files = []
    for path in _claude("projects").glob("*/*.jsonl"):
        try:
            files.append((path.stat().st_mtime, path))
        except OSError:
            continue
    rows = []
    for modified, path in sorted(files, key=lambda item: item[0], reverse=True):
        if len(rows) >= limit * 2:  # newest by file time; the real order is decided below
            break
        if path.stem in known or not _SESSION_ID.fullmatch(path.stem):
            continue
        try:
            cwd, title = _head(path)
            tail = _tail_rows(path)
            title = _tail_title(tail) or title
            if cwd and title and Path(cwd).is_dir() and _bridge_started(path):
                rows.append({"id": path.stem, "cwd": cwd, "title": title, "modified": _last_message_time(tail, modified)})
        except OSError:
            continue
    return sorted(rows, key=lambda row: row["modified"], reverse=True)[:limit]


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # query only: never ends the process
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def _is_open(session_id: str) -> bool:
    """Whether a running Claude Code has the conversation open. It keeps one record per session. Blocking."""
    for record in _claude("sessions").glob("*.json"):
        try:
            session = json.loads(record.read_bytes())
        except (OSError, ValueError):
            continue
        if isinstance(session, dict) and session.get("sessionId") == session_id                 and isinstance(session.get("pid"), int) and _pid_alive(session["pid"]):
            return True
    return False


async def pick_folder(start: str) -> str | None:
    """Ask Windows for a folder. The bridge runs on the same machine as the browser. None when cancelled."""
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "pick-folder.ps1"),
            env={**os.environ, "BRIDGE_PICK_START": start},
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW)
    except OSError:
        raise BridgeError(503, "Unable to open the folder dialog.") from None
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=300)
    except TimeoutError:
        process.kill()
        raise BridgeError(504, "The folder dialog timed out.") from None
    return stdout.decode("utf-8", "replace").strip() or None


async def _manager_call(operation: Awaitable[T], *, conflict: bool = False, show_message: bool = False) -> T:
    try:
        return await operation
    except KeyError:
        raise BridgeError(404, "Session or permission request not found.") from None
    except ValueError as error:
        if conflict:
            raise BridgeError(409, "Session is busy or unavailable.") from None
        raise BridgeError(400, str(error) if show_message else "Invalid session operation.") from None
    except OSError:
        raise BridgeError(503, "Unable to complete the session operation.") from None


class UIApi:
    def __init__(self, manager: SessionManager, store: Store) -> None:
        self.manager = manager
        self.store = store
        self._stop_lock = asyncio.Lock()
        self._stopping: asyncio.Task[None] | None = None

    def _session(self, request: Request) -> Session:
        session = self.manager.get(request.path_params["id"])
        if session is None:
            raise BridgeError(404, "Session not found.")
        return session

    async def sessions(self, request: Request) -> Response:
        return JSONResponse([{**asdict(session), "asking": self.manager.asking(session.id),
                              "background_tasks": self.manager.background_tasks(session.id)}
                             for session in self.manager.list()])

    async def create(self, request: Request) -> Response:
        body = await _body(request, CREATE_FIELDS | {"resume", "fork"})
        settings = await self._settings()
        resume = body.get("resume")
        if resume is not None and not _SESSION_ID.fullmatch(_text("resume", resume)):
            raise BridgeError(400, "Invalid resume session ID.")
        notice = None
        # The saved conversation is read while the provider checks run.
        reading = asyncio.create_task(asyncio.to_thread(saved_history, resume)) if resume is not None else None
        if resume is not None:
            derived, notice = await self._resume_fields(resume, settings)
            body = {**derived, **body}
        fields = {field: body.get(field, settings[f"default_{field}"]) for field in CREATE_FIELDS}
        cwd = await _cwd(fields.pop("cwd"))
        fields = {name: _text(name, value) for name, value in fields.items()}
        past = await reading if reading is not None else []
        session = await _manager_call(self.manager.create(cwd=cwd, **fields, resume=resume, history=past, fork=body.get("fork") is True), show_message=True)
        if notice:
            self.manager.notify(session.id, notice)
        return JSONResponse(asdict(session), status_code=201)

    async def _resume_fields(self, resume: str, settings: dict) -> tuple[dict, str | None]:
        """Settings a resumed conversation used before, and a notice when the provider changed. A provider that
        is down gives way to Codex, then to Claude, as in cli.bat."""
        info = await asyncio.to_thread(_resume_info, resume)
        if info is None:
            return {}, None
        provider, tier = await asyncio.to_thread(_infer_provider, info)
        wanted = provider or settings["default_provider"]
        tier = tier or settings["default_model"]
        for candidate in dict.fromkeys([wanted, "codex", "claude"]):
            if await _usable(candidate):
                break
        if candidate == "claude" or _api_is_plain(candidate):
            if tier not in PLAIN_MODELS:
                tier = "opus"  # plain Claude and tierless API providers have no Extreme tier
        fields = {"provider": candidate, "model": tier}
        if info["cwd"]:
            fields["cwd"] = info["cwd"]
        if info["permission_mode"] in CHOICES["permission_mode"]:
            fields["permission_mode"] = info["permission_mode"]
        notice = None
        if candidate != wanted:
            notice = f"{PROVIDER_LABELS[wanted]} is not available. Continuing on {PROVIDER_LABELS[candidate]}."
        return fields, notice

    async def get(self, request: Request) -> Response:
        return JSONResponse(asdict(self._session(request)))

    async def update(self, request: Request) -> Response:
        current = self._session(request)
        body = await _body(request, UPDATE_FIELDS)
        fields = {}
        for field, value in body.items():
            if field == "auto" and not isinstance(value, bool):
                raise BridgeError(400, "auto must be true or false.")
            fields[field] = value if field == "auto" else _text(field, value)
        new = fields.get("provider")
        if new is not None and new != current.provider:
            # Like /bridge in the terminal: a provider that cannot be reached is an error, never a silent fallback.
            if not await _usable(new):
                raise BridgeError(409, f"{PROVIDER_LABELS[new]} is not available right now.")
            if (new == "claude" or _api_is_plain(new)) and fields.get("model", current.model) not in PLAIN_MODELS:
                fields["model"] = "opus"  # plain Claude and tierless API providers have no Extreme tier
        session = await _manager_call(self.manager.update(current.id, **fields), conflict=True)
        return JSONResponse(asdict(session))

    async def close(self, request: Request) -> Response:
        await _manager_call(self.manager.close(self._session(request).id))
        return Response(status_code=204)

    async def message(self, request: Request) -> Response:
        session_id = self._session(request).id
        body = await _body(request, {"text", "attachments"})
        text = _text("text", body.get("text"))
        if not text.strip():
            raise BridgeError(400, "Expected non-empty message text.")
        attachments = _attachments(body.get("attachments", []))
        await _manager_call(self.manager.send(session_id, text, attachments), conflict=True)
        return Response(status_code=204)

    async def stop(self, request: Request) -> Response:
        await _manager_call(self.manager.stop(self._session(request).id))
        return Response(status_code=204)

    async def permission(self, request: Request) -> Response:
        session_id = self._session(request).id
        body = await _body(request, {"request_id", "behavior", "message", "apply_suggestion"})
        request_id = _text("request_id", body.get("request_id"))
        behavior = _text("behavior", body.get("behavior"))
        message = body.get("message")
        if message is not None:
            message = _text("message", message)
        apply_suggestion = body.get("apply_suggestion", False)
        if not request_id.strip() or not isinstance(apply_suggestion, bool):
            raise BridgeError(400, "Expected a request ID and a boolean apply_suggestion flag.")
        await _manager_call(self.manager.answer(session_id, request_id, behavior, message, apply_suggestion))
        return Response(status_code=204)

    async def events(self, request: Request) -> Response:
        session_id = self._session(request).id
        last = request.headers.get("last-event-id", request.query_params.get("last"))
        try:
            if last is not None and not re.fullmatch(r"[0-9]+", last):
                raise ValueError
            last_seq = int(last) if last is not None else None
        except ValueError:
            raise BridgeError(400, "The event cursor must be a non-negative integer.") from None
        return EventResponse(self.manager.subscribe(session_id, last_seq))

    async def providers(self, request: Request) -> Response:
        rows = []
        for provider in PROVIDERS:
            models, labels = await asyncio.to_thread(_provider_models, provider)
            rows.append({"id": provider, "label": PROVIDER_LABELS[provider], "models": models, "model_labels": labels})
        return JSONResponse(rows)

    async def _settings(self) -> dict:
        settings = await self.store.settings()
        if not settings["default_cwd"]:
            settings["default_cwd"] = await _default_folder()
        return settings

    async def settings(self, request: Request) -> Response:
        return JSONResponse(await self._settings())

    async def history(self, request: Request) -> Response:
        known = {session.claude_session_id for session in self.manager.list() if session.claude_session_id}
        return JSONResponse(await asyncio.to_thread(_history, known))

    async def stop_soon(self) -> None:
        """Close every session and exit, a moment after the answer left. The marker lets setup.bat close without a
        pause."""
        async def stop() -> None:
            await asyncio.sleep(0.3)
            await self.manager.shutdown()
            os._exit(0)
        async with self._stop_lock:
            if self._stopping is not None:
                return
            try:
                await asyncio.to_thread((ROOT / ".bridge.restart").write_text, "restart", encoding="ascii")
            except OSError:
                pass  # a visible terminal then shows its pause once
            self._stopping = asyncio.create_task(stop())

    async def stop_bridge(self, request: Request) -> Response:
        """Stop the whole bridge, as Ctrl+C in its terminal does."""
        await self.stop_soon()
        return Response(status_code=204)

    async def update_status(self, request: Request) -> Response:
        """Whether a newer release exists, asked of tools/update.ps1 so that the download rules stay in one place."""
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "update.ps1"),
                "-Check", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW)
            async with asyncio.timeout(60):
                stdout, _ = await process.communicate()
        except (OSError, TimeoutError):
            raise BridgeError(503, "Unable to check for an update.") from None
        text = stdout.decode("utf-8", "replace").strip()
        if process.returncode not in (0, 2):
            raise BridgeError(502, text or "Unable to check for an update.")
        return JSONResponse({"available": process.returncode == 2, "message": text})

    async def update_apply(self, request: Request) -> Response:
        """Update and start again: a detached script waits for this process to end, so it survives it."""
        script = ROOT / "tools" / "apply-update.ps1"
        port = request.url.port or 29654
        flags = 0x00000200 | 0x08000000 if os.name == "nt" else 0  # new group, hidden console
        try:
            await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-Port", str(port),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=flags)
        except OSError:
            raise BridgeError(503, "Unable to start the update.") from None
        await self.stop_soon()
        return Response(status_code=204)

    async def update_log(self, request: Request) -> Response:
        """What the last update said, once; the page reads it when the bridge is back."""
        log = ROOT / ".update.log"
        try:
            text = await asyncio.to_thread(log.read_text, encoding="utf-8-sig")
            await asyncio.to_thread(log.unlink)
        except OSError:
            text = ""
        return JSONResponse({"log": text.strip()})

    async def delete_history(self, request: Request) -> Response:
        """Move a saved conversation to the Recycle Bin, as cli.bat's list does."""
        session_id = request.path_params["id"]
        if not _SESSION_ID.fullmatch(session_id):
            raise BridgeError(400, "Invalid conversation ID.")
        if any(session.claude_session_id == session_id for session in self.manager.list()):
            raise BridgeError(409, "A session here has this conversation. Close that session first.")
        found = await asyncio.to_thread(lambda: next(_claude("projects").glob(f"*/{session_id}.jsonl"), None))
        if found is None:
            raise BridgeError(404, "Conversation not found.")
        if await asyncio.to_thread(_is_open, session_id):
            raise BridgeError(409, "Not deleted: it is open in a running session. Close that one first.")
        try:
            process = await asyncio.create_subprocess_exec(
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools" / "recycle.ps1"),
                "-Transcript", str(found), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                creationflags=_NO_WINDOW)
            code = await asyncio.wait_for(process.wait(), timeout=60)
        except (OSError, TimeoutError):
            raise BridgeError(503, "Unable to move the conversation to the Recycle Bin.") from None
        if code != 0:
            raise BridgeError(503, "Not deleted: the Recycle Bin refused it.")
        return Response(status_code=204)

    async def folder(self, request: Request) -> Response:
        body = await _body(request, {"start"})
        start = body.get("start", "")
        path = await pick_folder(start if isinstance(start, str) and "\0" not in start else "")
        return JSONResponse({"path": path})

    async def test(self, request: Request) -> Response:
        """Check a provider (no model: is it reachable) or one of its models (a one-word answer through Claude Code)."""
        body = await _body(request, {"provider", "model"})
        provider = _text("provider", body.get("provider"))
        if "model" not in body:
            ok = await _usable(provider)
            return JSONResponse({"ok": ok, "message": f"{PROVIDER_LABELS[provider]} is " + ("available." if ok else "not available.")})
        ok, message = await self.manager.probe(provider, _text("model", body["model"]))
        return JSONResponse({"ok": ok, "message": message})

    async def keys(self, request: Request) -> Response:
        """The API providers of providers.json, with what each has saved."""
        table = await asyncio.to_thread(api_providers)
        rows = []
        for provider_id, spec in table.items():
            entry = await asyncio.to_thread(saved, provider_id)
            rows.append(_key_row(provider_id, spec, entry))
        return JSONResponse({"providers": rows})

    async def key_save(self, request: Request) -> Response:
        provider_id = request.path_params["id"]
        table = await asyncio.to_thread(api_providers)
        spec = table.get(provider_id)
        if spec is None:
            raise BridgeError(404, "Unknown provider.")
        allowed = {"url", "key", *_api_tier_ids(spec)}
        if spec.get("window") is not None:
            allowed.add("window")
        body = await _body(request, allowed)
        if "url" not in body:
            raise BridgeError(400, "url is required.")
        url = _api_url(body["url"])
        key = body.get("key")
        if key is not None:
            key = _text("key", key)
            if not key:
                raise BridgeError(400, "key must not be empty.")
        tiers = {}
        for tier in _api_tier_ids(spec):
            if tier in body:
                text = _text(tier, body[tier])
                if not _TIER_ID.match(text):
                    raise BridgeError(400, f"{tier} must not contain spaces or control characters.")
                tiers[tier] = text
        window = body.get("window")
        if "window" in body and (isinstance(window, bool) or type(window) is not int or window <= 0):
            raise BridgeError(400, "window must be a positive integer.")
        try:
            await asyncio.to_thread(save, provider_id, url=url, key=key, tiers=tiers, window=window)
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
        except OSError:
            raise BridgeError(503, "Unable to save the API key.") from None
        return JSONResponse(_key_row(provider_id, spec, await asyncio.to_thread(saved, provider_id)))

    async def key_delete(self, request: Request) -> Response:
        provider_id = request.path_params["id"]
        if provider_id not in await asyncio.to_thread(api_providers):
            raise BridgeError(404, "Unknown provider.")
        await asyncio.to_thread(delete, provider_id)
        return Response(status_code=204)

    async def save_settings(self, request: Request) -> Response:
        body = await _body(request, set(DEFAULT_SETTINGS))
        for name, value in body.items():
            field = name.removeprefix("default_")
            body[name] = await _cwd(value, allow_empty=True) if field == "cwd" else _text(field, value)
        try:
            await self.store.save_settings(body)
        except OSError:
            raise BridgeError(503, "Unable to save UI settings.") from None
        return await self.settings(request)

    async def mcp_list(self, request: Request) -> Response:
        servers = await asyncio.to_thread(states)
        return JSONResponse({"servers": servers})

    async def media(self, request: Request) -> Response:
        """Serve one file from <bridge dir>/media: a plain file name, an allowed suffix,
        matching content type, nosniff and range requests. Anything else is 404."""
        name = request.path_params["name"]
        file = _media_file(name)
        if file is None or not await asyncio.to_thread(file.is_file):
            raise BridgeError(404, "Media file not found.")
        return FileResponse(file, media_type=_MEDIA_TYPES[file.suffix[1:].lower()],
                            headers={"x-content-type-options": "nosniff"})

    async def mcp_switch(self, request: Request) -> Response:
        body = await _body(request, {"enabled"})
        enabled = body.get("enabled")
        if not isinstance(enabled, bool):
            raise BridgeError(400, "enabled must be true or false.")
        server_id = request.path_params["id"]
        try:
            await asyncio.to_thread(set_enabled, server_id, enabled)
        except KeyError:
            raise BridgeError(404, "MCP server not found.") from None
        except OSError:
            raise BridgeError(503, "Unable to save the MCP server switch.") from None
        return JSONResponse({"servers": await asyncio.to_thread(states)})


def ui_routes(api: UIApi, web_dir: Path) -> list[BaseRoute]:
    static = UIStaticFiles(directory=web_dir, html=True, check_dir=False)

    async def index(request: Request) -> Response:
        # The page loads api/ and ./*.js relative to /ui/, so /ui itself must redirect.
        return RedirectResponse("/ui/", status_code=307, headers=NO_STORE)

    return [
        Mount("/ui/api", routes=[
            Route("/sessions", api.sessions),
            Route("/sessions", api.create, methods=["POST"]),
            Route("/sessions/{id}", api.get),
            Route("/sessions/{id}", api.update, methods=["PATCH"]),
            Route("/sessions/{id}", api.close, methods=["DELETE"]),
            Route("/sessions/{id}/message", api.message, methods=["POST"]),
            Route("/sessions/{id}/stop", api.stop, methods=["POST"]),
            Route("/sessions/{id}/permission", api.permission, methods=["POST"]),
            Route("/sessions/{id}/events", api.events),
            Route("/providers", api.providers),
            Route("/keys", api.keys),
            Route("/keys/{id}", api.key_save, methods=["PUT"]),
            Route("/keys/{id}", api.key_delete, methods=["DELETE"]),
            Route("/settings", api.settings),
            Route("/settings", api.save_settings, methods=["PUT"]),
            Route("/mcp", api.mcp_list),
            Route("/mcp/{id}", api.mcp_switch, methods=["PUT"]),
            Route("/folder", api.folder, methods=["POST"]),
            Route("/test", api.test, methods=["POST"]),
            Route("/media/{name}", api.media),
            Route("/history", api.history),
            Route("/stop", api.stop_bridge, methods=["POST"]),
            Route("/update", api.update_status),
            Route("/update", api.update_apply, methods=["POST"]),
            Route("/update/log", api.update_log),
            Route("/history/{id}", api.delete_history, methods=["DELETE"]),
        ], middleware=[Middleware(RequireUIHeader)]),
        Route("/ui", index),
        Mount("/ui", app=static),
    ]
