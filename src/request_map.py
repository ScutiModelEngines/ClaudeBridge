"""Pure mapping from an Anthropic Messages request to a Codex Responses request."""
from __future__ import annotations

from typing import Any

from src.errors import BridgeError
from src.message_items import assistant_items, blocks_of, message_item, short_name, user_items
from src.reasoning import INCLUDE, drop_orphans
from src.token_estimate import estimate_tokens

EFFORTS = {"low", "medium", "high", "xhigh", "max"}  # Claude Code sends these names; Codex takes them too
CHOICES = {"auto": "auto", "any": "required", "none": "none"}
PARALLEL_TOOL_HINT = (
    "Before making tool calls, group the calls that can safely run together. When parallel tools are enabled, "
    "emit all independent calls in the same assistant message as one parallel batch and wait for the whole "
    "batch of results. Run calls that depend on those results or modify the same state in a later batch."
)


def to_codex(body: Any, session_id: str | None = None,
             tiers: dict[str, str] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """Return the Codex payload and the map from shortened tool names back to the originals."""
    try:
        return _build(body, session_id, tiers or {})
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise BridgeError(400, "Malformed request body.") from error


def count_tokens(body: Any, session_id: str | None = None, tiers: dict[str, str] | None = None) -> int:
    """Local input-token estimate for a request (about four characters per token, fixed cost for media)."""
    payload, _ = to_codex(body, session_id, tiers)
    return estimate_tokens(payload)


def resolve_model(model: str, tiers: dict[str, str]) -> str:
    """A GPT id passes. A full Claude id (from a plugin or agent) takes the model of its tier."""
    if model.startswith("gpt-"):
        return model
    if model.startswith("claude-"):
        words = model.split("[")[0].split("-")
        for tier, replacement in tiers.items():
            if tier in words:
                return replacement
    raise BridgeError(400, f"Model {model!r} is not a GPT model and names no known tier. "
                           "Choose the tier models with: setup.bat models")


def _build(body: dict[str, Any], session_id: str | None,
           tiers: dict[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    model = resolve_model(body["model"], tiers)
    system = "\n\n".join(block["text"] for block in blocks_of(body.get("system") or []))
    items: list[dict[str, Any]] = []
    for message in body["messages"]:
        blocks = blocks_of(message["content"])
        if message["role"] == "assistant":
            items += assistant_items(blocks, model)
        elif message["role"] == "system":
            items.append(message_item("developer", [{"type": "input_text", "text": block["text"]} for block in blocks]))
        else:
            items += user_items(blocks)
    _repeat_note(items)
    output = body.get("output_config") or {}
    effort = output.get("effort")
    # Claude Code's background calls to the haiku tier carry no "thinking" field, yet ask for the session's effort.
    if "thinking" not in body and [tier for tier, name in tiers.items() if name == model] == ["haiku"]:
        effort = "low"
    payload: dict[str, Any] = {
        "model": model, "instructions": system or "You are a helpful assistant.", "input": drop_orphans(items),
        "reasoning": {"effort": effort if effort in EFFORTS else "medium"}, "store": False, "stream": True}
    names: dict[str, str] = {}
    tools = []
    hosted: set[str] = set()  # names of the server tools that Codex runs itself
    for tool in body.get("tools") or []:
        if "input_schema" not in tool:  # server tools run at Anthropic; only web search has a Codex counterpart
            if str(tool.get("type")).startswith("web_search"):
                tools.append(_web_search(tool))
                hosted.add(tool.get("name"))
            continue
        name = short_name(tool["name"])
        names[name] = tool["name"]
        tools.append({"type": "function", "name": name, "description": tool.get("description") or "",
                      "parameters": tool["input_schema"], "strict": False})
    if tools:
        choice = body.get("tool_choice") or {"type": "auto"}
        payload["tools"] = tools
        payload["parallel_tool_calls"] = not choice.get("disable_parallel_tool_use", False)
        if names and payload["parallel_tool_calls"] and choice["type"] != "none" and PARALLEL_TOOL_HINT not in system:
            payload["instructions"] += "\n\n" + PARALLEL_TOOL_HINT
        if choice["type"] != "tool":
            payload["tool_choice"] = CHOICES[choice["type"]]
        elif short_name(choice["name"]) in names:
            payload["tool_choice"] = {"type": "function", "name": short_name(choice["name"])}
        elif choice["name"] in hosted and len(tools) == 1:
            payload["tool_choice"] = "required"
    # Ask for replayable reasoning only when the client takes thinking blocks. A web search call between the
    # reasoning and the answer cannot be sent back, so a search request asks for none.
    thinking = body.get("thinking") or {}
    if thinking.get("type", "disabled") != "disabled":
        if thinking.get("display") != "omitted":
            payload["reasoning"]["summary"] = "auto"  # shown as a thinking block
        if not hosted:
            payload["include"] = [INCLUDE]
    form = output.get("format") or {}
    if form.get("type") == "json_schema":
        payload["text"] = {"format": {"type": "json_schema", "name": "output", "schema": form["schema"], "strict": False}}
    if session_id:
        payload["prompt_cache_key"] = session_id
    return payload, names


REPEAT_LIMIT = 3  # failures of one identical call, in a row, before the model is told to stop


def _repeat_note(items: list[dict[str, Any]]) -> None:
    """When the same call has failed REPEAT_LIMIT times in a row, add a note to the newest error. The model
    sometimes loops on a failing call without changing it, and Claude Code never stops it."""
    calls = {item["call_id"]: (item["name"], item["arguments"]) for item in items if item["type"] == "function_call"}
    first, count = None, 0
    for item in reversed(items):
        if item["type"] != "function_call_output":
            continue
        call = calls.get(item["call_id"])
        if call is None or not str(item["output"]).startswith("Error: ") or first not in (None, call):
            break
        first, count = call, count + 1
        if count == 1:
            newest = item
    if count >= REPEAT_LIMIT:
        newest["output"] += (f"\n\n[claude-bridge] This exact call has failed {count} times in a row with an error. "
                             "Do not run it again. Change it, check the path, or tell the user what blocks you.")


def _web_search(tool: dict[str, Any]) -> dict[str, Any]:
    """The Codex hosted search in place of the Anthropic one. `max_uses` has no counterpart."""
    if tool.get("blocked_domains"):  # refuse: dropping the filter would widen the search without a word
        raise BridgeError(400, "The bridge cannot block domains in a web search. Search without blocked_domains.")
    search: dict[str, Any] = {"type": "web_search", "external_web_access": True}
    if tool.get("allowed_domains"):
        search["filters"] = {"allowed_domains": tool["allowed_domains"]}
    return search
