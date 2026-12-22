"""Saved-conversation, provider and folder queries shared by the web UI routes. Blocking helpers; callers run
them on a worker thread through asyncio.to_thread."""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Awaitable, TypeVar

import httpx
from starlette.requests import Request

from src.app import _read_body
from src.auth import AuthStore
from src.errors import BridgeError
from src.mcp_servers.router_settings import bridge_dir
from src.tiers import ROOT, load_claude_tiers, load_tiers
from src.ui.events import active_rows
from src.ui.runner import _API, _API_TABLE, _ROUTERS, PROVIDERS
from src.ui.session_policy import claude_dir
from src.ui.titles import TITLE_LIMIT, is_rough, short_title
from src.ui.session_support import (OpenIds, FREEMODELS_BY_TIER, FREEMODELS_LABELS, FREEMODELS_MODELS, FREEMODELS_TIER, TURNS_FILE)

PROVIDER_LABELS = {"codex": "Codex", "claude": "Claude", "freellmapi": "FreeLLMAPI", "omniroute": "OmniRoute",
                   "freemodels": "FreeRouter",
                   **{provider_id: entry["name"] for provider_id, entry in _API_TABLE.items()}}
MODELS = ("haiku", "sonnet", "opus", "fable")
TIER_NAMES = {"haiku": "Light", "sonnet": "Standard", "opus": "Heavy", "fable": "Extreme"}
PLAIN_MODELS = ("haiku", "sonnet", "opus")
CHOICES = {
    "provider": PROVIDERS,
    "model": OpenIds((*MODELS, *FREEMODELS_MODELS)),
    "effort": ("low", "medium", "high", "xhigh", "max"),
    "permission_mode": ("default", "acceptEdits", "plan", "bypassPermissions"),
    "behavior": ("allow", "deny"),
}
CREATE_FIELDS = {"cwd", "provider", "model", "effort", "permission_mode"}
UPDATE_FIELDS = {"cwd", "title", "provider", "model", "effort", "permission_mode", "auto", "auto_compact"}
WORKFLOW_FIELDS = {"action", "title", "prompt", "model", "files", "depends_on", "task_id", "plan", "review", "request_id", "behavior", "message", "provider", "effort"}
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # the bridge is hidden: a child console would flash
T = TypeVar("T")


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


def _title(value: object) -> str:
    title = _text("title", value).strip()
    if not title or len(title) > TITLE_LIMIT:
        raise BridgeError(400, f"Enter a session title, up to {TITLE_LIMIT} characters.")
    return title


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
    if provider == "freemodels":
        return dict(FREEMODELS_BY_TIER)
    saved = _router_settings(provider)
    tiers = {tier: saved[tier] for tier in MODELS if isinstance(saved.get(tier), str)}
    spec = _API_TABLE.get(provider)
    if spec:
        for tier in MODELS:
            default = spec.get(tier)
            if tier not in tiers and isinstance(default, str):
                tiers[tier] = default
    return tiers


def _router_settings(provider: str) -> dict:
    """The saved router entry (it holds an encrypted key: callers read only the url and the tier ids)."""
    try:
        saved = json.loads((bridge_dir() / "routers.json").read_bytes().decode("utf-8-sig"))[provider]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _provider_models(provider: str) -> tuple[tuple[str, ...], dict[str, str]]:
    """Model ids and their labels. Claude and API providers without tier ids keep their own names;
    the others show the tier and the model behind it."""
    if provider == "claude":  # four tiers, each on the Claude model of claude-models.json
        tiers = load_claude_tiers()
        return MODELS, {model: TIER_NAMES[model] + (f" · {tiers[model]}" if model in tiers else "") for model in MODELS}
    if _api_is_plain(provider):
        return PLAIN_MODELS, {model: model.title() for model in PLAIN_MODELS}
    if provider == "freemodels":
        return FREEMODELS_MODELS, dict(FREEMODELS_LABELS)
    tiers = _tier_models(provider)
    labels = {model: TIER_NAMES[model] + (f" · {tiers[model]}" if model in tiers else "") for model in MODELS}
    return MODELS, labels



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
        if not title and row.get("type") == "user" and not row.get("isMeta") and isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, list):
                content = next((part.get("text") for part in content
                                if isinstance(part, dict) and part.get("type") == "text"), None)
            # Text that starts with "<" is a command notice, not what the user typed.
            if isinstance(content, str) and content.strip() and not content.lstrip().startswith("<"):
                title = short_title(content) or None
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


def _own_title(rows: list[dict]) -> str | None:
    """A name from /rename or the web UI, else the title a model wrote. A name cut from a prompt does not count."""
    for kind, key in (("custom-title", "customTitle"), ("ai-title", "aiTitle")):
        for row in rows:
            if row.get("type") == kind and isinstance(row.get(key), str):
                text = re.sub(r"[\x00-\x20\x7f-\x9f]+", " ", row[key]).strip()
                if text and not is_rough(text):
                    return text[:TITLE_LIMIT].rstrip()
                break  # the newest of each kind counts
    return None


def _last_prompt(rows: list[dict]) -> str | None:
    return next((short_title(row["lastPrompt"]) or None for row in rows
                 if row.get("type") == "last-prompt" and isinstance(row.get("lastPrompt"), str)), None)


_ORIGINS = {"FreeLLMAPI": "freellmapi", "OmniRoute": "omniroute", "FreeModels": "freemodels",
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


def _resume_info(session_id: str) -> dict | None:
    """What a saved conversation used last: folder, model, permission mode and router. Blocking."""
    for path in claude_dir("projects").glob(f"*/{session_id}.jsonl"):
        cwd, first = _head(path)
        tail = _tail_rows(path)
        own = _own_title(tail)
        model = mode = None
        for row in tail:
            message = row.get("message")
            if (model is None and row.get("type") == "assistant" and isinstance(message, dict)
                    and isinstance(message.get("model"), str) and message["model"] != "<synthetic>"):
                model = message["model"]
            if mode is None and isinstance(row.get("permissionMode"), str):
                mode = row["permissionMode"]
        return {"cwd": cwd, "model": model, "permission_mode": mode, "origin": _origin(path),
                "title": own or first or _last_prompt(tail), "auto_title": own is None}
    return None


def _saved_turns(path: Path) -> dict[str, dict]:
    """Closing lines by the transcript row they belong to (`record_turn`). Blocking."""
    turns = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                turns[row["uuid"]] = row["done"]
            except (ValueError, KeyError, TypeError):
                continue
    except (OSError, UnicodeDecodeError):
        pass
    return turns


def saved_history(session_id: str) -> list[dict]:
    """The saved conversation rows in transcript order; the last answer of a turn carries its closing line as
    `ccbTurn`. Blocking."""
    for path in claude_dir("projects").glob(f"*/{session_id}.jsonl"):
        rows = []
        turns = _saved_turns(path.with_suffix("") / TURNS_FILE)
        with path.open("rb") as file:
            for line in file:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    if row.get("uuid") in turns:
                        row["ccbTurn"] = turns[row["uuid"]]
                    rows.append(row)
        return active_rows(rows)
    return []


def _guess_provider(model: str | None) -> tuple[str | None, str | None]:
    """Provider and tier that a model id belongs to, from the saved tier lists. (None, None) when unknown."""
    if not model:
        return None, None
    if model in FREEMODELS_MODELS:
        return "freemodels", model
    for provider in (*_ROUTERS, *_API):
        # A "bridge" provider takes the same GPT ids as Codex, an "api_key" one the same Claude ids as Claude:
        # only its origin record names it.
        if _API_TABLE.get(provider, {}).get("auth") in ("bridge", "api_key"):
            continue
        for tier, known in _tier_models(provider).items():
            if known == model:
                return provider, tier
    codex = load_tiers()
    for tier in MODELS:
        if codex.get(tier) == model:
            return "codex", tier
    if model.startswith("gpt-"):
        return "codex", None
    for tier in MODELS:
        if tier in model:
            return "claude", tier
    return None, None


def _infer_provider(info: dict) -> tuple[str | None, str | None]:
    """Provider and tier of a conversation. The router record cli.bat keeps wins over the model id."""
    if info.get("model") in FREEMODELS_MODELS:
        return "freemodels", info["model"]
    if info["origin"]:
        if info["origin"] == "freemodels":
            model = info.get("model")
            if model in FREEMODELS_BY_TIER:
                return "freemodels", FREEMODELS_BY_TIER[model]
            return "freemodels", None
        tiers = _tier_models(info["origin"])
        tier = next((tier for tier in MODELS if tiers.get(tier) == info["model"]), None)
        if tier is None and _api_is_plain(info["origin"]):  # its model ids are Claude's own
            tier = next((name for name in PLAIN_MODELS if name in (info["model"] or "")), None)
        return info["origin"], tier
    return _guess_provider(info["model"])


def _codex_ready() -> bool:
    return AuthStore(bridge_dir(), None).logged_in()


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


_USABLE_CACHE: dict[str, tuple[float, bool]] = {}


_USABLE_REFRESH: dict[str, asyncio.Task] = {}


async def _usable_cached(provider: str) -> bool:
    """`_usable`, remembered; a stale answer is returned at once and renewed in the background, so the list never waits."""
    now = time.monotonic()
    hit = _USABLE_CACHE.get(provider)
    if hit is None:
        ok = await _usable(provider)
        _USABLE_CACHE[provider] = (now, ok)
        return ok
    if now - hit[0] >= 30 and provider not in _USABLE_REFRESH:
        async def renew() -> None:
            try:
                _USABLE_CACHE[provider] = (time.monotonic(), await _usable(provider))
            finally:
                _USABLE_REFRESH.pop(provider, None)
        _USABLE_REFRESH[provider] = asyncio.create_task(renew())
    return hit[1]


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
                    model = found.group(1)
                    return model.startswith(b"gpt-") or model.decode("utf-8", errors="replace") in FREEMODELS_MODELS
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


def _last_model(rows: list[dict]) -> str | None:
    """The model of the newest answer in a conversation (rows newest first), None when it has none."""
    for row in rows:
        message = row.get("message")
        if (row.get("type") == "assistant" and isinstance(message, dict)
                and isinstance(message.get("model"), str) and message["model"] != "<synthetic>"):
            return message["model"]
    return None


def _history(known: set[str], limit: int = 30) -> list[dict]:
    """The newest bridge conversations Claude Code saved on disk (cli.bat tabs), minus those the UI already has.
    Blocking."""
    files = []
    for path in claude_dir("projects").glob("*/*.jsonl"):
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
            title = _own_title(tail) or title or _last_prompt(tail)
            if cwd and title and Path(cwd).is_dir() and _bridge_started(path):
                provider, tier = _infer_provider({"model": _last_model(tail), "origin": _origin(path)})
                rows.append({"id": path.stem, "cwd": cwd, "title": title, "modified": _last_message_time(tail, modified),
                             "provider": provider, "model": tier or _last_model(tail)})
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
    for record in claude_dir("sessions").glob("*.json"):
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


