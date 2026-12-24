"""The stream-json lines the bridge writes to Claude Code."""
from __future__ import annotations


def _control_response(request_id: str, response: dict) -> dict:
    return {"type": "control_response", "response": {
        "subtype": "success", "request_id": request_id, "response": response}}


def control_allow(request_id: str, updated_input: dict) -> dict:
    return _control_response(request_id, {"behavior": "allow", "updatedInput": updated_input})


def control_deny(request_id: str, message: str) -> dict:
    return _control_response(request_id, {"behavior": "deny", "message": message})


def user_line(text: str, attachments: list[dict] | None = None) -> dict:
    """A user turn. Attachments are content blocks (a picture, or a text file written out) sent after the text."""
    content = [{"type": "text", "text": text}, *attachments] if attachments else text
    return {"type": "user", "message": {"role": "user", "content": content}}
