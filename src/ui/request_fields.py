"""The fields of a web UI request, checked. A bad one is a BridgeError 400."""
from __future__ import annotations

import asyncio
from pathlib import Path

from starlette.requests import Request

from src.default_models import DEFAULT
from src.errors import BridgeError
from src.request_body import read_json
from src.ui.providers.provider_ids import FREEMODELS_MODELS, MODELS, PROVIDERS, OpenIds
from src.ui.sandbox.place import is_sandbox, parse
from src.ui.titles import TITLE_LIMIT

CHOICES = {
    "provider": PROVIDERS,
    "model": OpenIds((*MODELS, DEFAULT, *FREEMODELS_MODELS)),
    "effort": ("low", "medium", "high", "xhigh", "max"),
    "permission_mode": ("default", "acceptEdits", "plan", "bypassPermissions"),
    "behavior": ("allow", "deny"),
}
_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_MAX_ATTACHMENTS, _MAX_IMAGE, _MAX_TEXT = 5, 5_000_000, 200_000


async def json_body(request: Request, allowed: set[str]) -> dict:
    try:
        body = await read_json(request)
    except RecursionError:
        raise BridgeError(400, "The request body is nested too deeply.") from None
    if not isinstance(body, dict) or body.keys() - allowed:
        raise BridgeError(400, "Expected a JSON object with supported fields.")
    return body


def attachment_blocks(items: object) -> list[dict]:
    """Content blocks for what the user attached: a picture as base64 data, a text file written out in a code fence.
    Each item is {name, type, data} (a picture) or {name, text}."""
    if not isinstance(items, list) or len(items) > _MAX_ATTACHMENTS:
        raise BridgeError(400, f"Expected at most {_MAX_ATTACHMENTS} attachments.")
    result = []
    for item in items:
        if not isinstance(item, dict) or item.keys() - {"name", "type", "data", "text"}:
            raise BridgeError(400, "Invalid attachment.")
        name = text_field("name", item.get("name"))[:200] or "file"
        if "data" in item:
            kind, data = text_field("type", item.get("type")), text_field("data", item["data"])
            if kind not in _IMAGE_TYPES or len(data) > _MAX_IMAGE * 4 // 3 + 4:
                raise BridgeError(400, f"{name}: unsupported or too large picture.")
            result.append({"name": name, "block": {"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}}})
        else:
            text = text_field("text", item.get("text"))
            if len(text) > _MAX_TEXT:
                raise BridgeError(400, f"{name}: the file is too large.")
            result.append({"name": name, "block": {"type": "text", "text": f"File {name}:\n```\n{text}\n```"}})
    return result


def text_field(field: str, value: object) -> str:
    if not isinstance(value, str):
        raise BridgeError(400, f"{field} must be a string.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise BridgeError(400, f"{field} must contain valid Unicode.") from None
    if field in CHOICES and value not in CHOICES[field]:
        raise BridgeError(400, f"Unsupported {field}.")
    return value


def title_field(value: object) -> str:
    title = text_field("title", value).strip()
    if not title or len(title) > TITLE_LIMIT:
        raise BridgeError(400, f"Enter a session title, up to {TITLE_LIMIT} characters.")
    return title


async def folder_field(value: object, *, allow_empty: bool = False) -> str:
    cwd = text_field("cwd", value)
    if allow_empty and cwd == "":
        return cwd
    if is_sandbox(cwd):  # whether it exists is seen when the session starts
        try:
            return parse(cwd).uri
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
    try:
        exists = cwd.strip() and "\0" not in cwd and await asyncio.to_thread(Path(cwd).is_dir)
    except OSError:
        exists = False
    if not exists:
        raise BridgeError(400, "cwd must be an existing directory.")
    return cwd
