"""A message typed in the browser, as the blocks its chat shows. Pure."""
from __future__ import annotations

from src.ui.conversations.saved_rows import with_attachment_note


def typed_blocks(text: str, attachments: list[dict] | None) -> list[dict]:
    blocks = [{"type": "text", "text": with_attachment_note(text, [item["name"] for item in attachments or ()])}]
    for item in attachments or ():
        block = item.get("block") or {}
        if block.get("type") == "image":
            source = block.get("source")
            source = source if isinstance(source, dict) else {}
            blocks.append({"type": "attachment", "name": item["name"],
                           "media_type": source.get("media_type", "image/png"), "data": source.get("data", "")})
        elif block.get("type") == "text":
            raw = str(block.get("text", ""))
            prefix = f"File {item['name']}:\n```\n"
            body = raw[len(prefix):-4] if raw.startswith(prefix) and raw.endswith("\n```") else raw
            blocks.append({"type": "attachment", "name": item["name"], "media_type": "text/plain", "text": body})
    return blocks
