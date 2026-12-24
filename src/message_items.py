"""Pure mapping from the messages of a request to Responses input items."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from src.reasoning import unwrap

NAME_LIMIT = 64  # OpenAI function name limit; Claude Code MCP tool names can be longer


def short_name(name: str) -> str:
    """Return a stable name that fits the limit."""
    if len(name) <= NAME_LIMIT:
        return name
    return f"{name[:NAME_LIMIT - 9]}_{hashlib.sha1(name.encode()).hexdigest()[:8]}"


def blocks_of(content: str | list) -> list[dict[str, Any]]:
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def message_item(role: str, parts: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "message", "role": role, "content": parts}


def _part(block: dict[str, Any]) -> dict[str, Any]:
    """One user block. An unsupported kind becomes a note, so the model knows something is missing."""
    if block["type"] == "text":
        return {"type": "input_text", "text": block["text"]}
    if block["type"] == "image":
        source = block["source"]
        url = source["url"] if source["type"] == "url" else f"data:{source['media_type']};base64,{source['data']}"
        return {"type": "input_image", "image_url": url}
    if block["type"] == "document":
        source = block.get("source") or {}
        if source.get("type") == "base64" and source.get("media_type") == "application/pdf":
            return {"type": "input_file", "filename": block.get("title") or "document.pdf",
                    "file_data": f"data:application/pdf;base64,{source['data']}"}
        if source.get("type") == "text":
            return {"type": "input_text", "text": source["data"]}
    return {"type": "input_text", "text": f"[unsupported {block['type']} block omitted]"}


def user_items(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []  # images and PDFs of tool results follow all results, in a user message
    for block in blocks:
        if block["type"] != "tool_result":
            parts.append(_part(block))
            continue
        if parts:
            items.append(message_item("user", parts))
            parts = []
        results = [_part(inner) for inner in blocks_of(block.get("content") or [])]
        files += [part for part in results if part["type"] != "input_text"]
        text ="\n".join(part["text"] for part in results if part["type"] == "input_text")
        items.append({"type": "function_call_output", "call_id": block["tool_use_id"],
                      "output": f"Error: {text}" if block.get("is_error") else text})
    if files or parts:
        items.append(message_item("user", files + parts))
    return items


def assistant_items(blocks: list[dict[str, Any]], model: str) -> list[dict[str, Any]]:
    """Text, tool calls and this bridge's reasoning blocks in order. Other thinking blocks are dropped."""
    items: list[dict[str, Any]] = []
    parts: list[dict[str, Any]] = []
    for block in blocks:
        if block["type"] == "text" and block["text"]:
            parts.append({"type": "output_text", "text": block["text"]})
            continue
        item = None
        if block["type"] == "tool_use":
            item = {"type": "function_call", "call_id": block["id"], "name": short_name(block["name"]),
                    "arguments": json.dumps(block["input"])}
        elif block["type"] == "redacted_thinking":
            item = unwrap(block, model)
        if item:
            if parts:
                items.append(message_item("assistant", parts))
                parts = []
            items.append(item)
    if parts:
        items.append(message_item("assistant", parts))
    return items
