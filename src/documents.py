"""Download PDF documents given by URL and inline them as base64 blocks. All I/O; request_map stays pure."""
from __future__ import annotations

import base64
from typing import Any
from urllib.parse import urlsplit

import httpx

from src.errors import BridgeError

MAX_PDF_BYTES = 32 * 1024 * 1024
PDF_MAGIC = b"%PDF-"


async def inline_pdf_documents(body: Any, http: httpx.AsyncClient) -> Any:
    """Return the request body with every PDF document URL replaced by a base64 document source."""
    if not isinstance(body, dict) or not isinstance(body.get("messages"), list):
        return body
    updated = dict(body)
    updated["messages"] = [await _walk(message, http) for message in body["messages"]]
    return updated


async def _walk(value: Any, http: httpx.AsyncClient) -> Any:
    if isinstance(value, list):
        return [await _walk(item, http) for item in value]
    if not isinstance(value, dict):
        return value
    source = value.get("source")
    if (value.get("type") == "document" and isinstance(source, dict) and source.get("type") == "url"
            and source.get("media_type") in (None, "application/pdf")):
        return await _download(value, source, http)
    if any(isinstance(item, (dict, list)) for item in value.values()):
        return {key: await _walk(item, http) for key, item in value.items()}
    return value


async def _download(block: dict[str, Any], source: dict[str, Any], http: httpx.AsyncClient) -> dict[str, Any]:
    url = source.get("url")
    if not isinstance(url, str):
        return block
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return block
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return block  # left for request_map to report as an omitted document
    try:
        async with http.stream("GET", url, follow_redirects=True, timeout=30.0) as response:
            if response.status_code != 200:
                raise BridgeError(502, f"The PDF could not be downloaded (HTTP {response.status_code}).")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data += chunk
                if len(data) > MAX_PDF_BYTES:
                    raise BridgeError(413, "The PDF is larger than 32 MiB.")
    except httpx.HTTPError as error:
        raise BridgeError(502, f"The PDF could not be downloaded ({type(error).__name__}).") from error
    if not data.startswith(PDF_MAGIC):
        raise BridgeError(400, "The document URL did not return a PDF.")
    encoded = base64.b64encode(bytes(data)).decode("ascii")
    return {**block, "source": {"type": "base64", "media_type": "application/pdf", "data": encoded}}
