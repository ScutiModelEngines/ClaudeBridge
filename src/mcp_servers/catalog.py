"""MCP server catalog: on/off switches and Claude Code MCP arguments.

Switches live in ~/.claude-bridge/mcp.json as {"<id>": bool}. A missing id, a
missing file or a broken file means enabled. Switches are written atomically.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import sys
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path

from .router_settings import bridge_dir, configured

ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True)
class Server:
    id: str
    name: str
    description: str
    module: str
    providers: tuple[str, ...]
    replaces: tuple[str, ...]
    default_on: bool = True
    timeout_ms: int = 90000


SERVERS: tuple[Server, ...] = (
    Server("search", "Web search",
           "Search the web through FreeLLMAPI or OmniRoute.",
           "src.mcp_servers.search", ("freellmapi", "omniroute"), ("WebSearch",), True),
    Server("rerank", "Rerank",
           "Order texts by how relevant they are to a query.",
           "src.mcp_servers.rerank", ("freellmapi", "omniroute"), (), False),
    Server("decision", "Decisions",
           "Answer yes/no, choice and score questions with probabilities.",
           "src.mcp_servers.decision", ("freellmapi", "omniroute"), (), False),
    Server("embeddings", "Text embeddings",
           "Turn text into embedding vectors for search and comparison.",
           "src.mcp_servers.embeddings", ("freellmapi", "omniroute"), (), False),
    Server("tts", "Text to speech",
           "Speak text aloud as audio.",
           "src.mcp_servers.tts", ("freellmapi", "omniroute"), (), False, 120000),
    Server("stt", "Speech to text",
           "Transcribe audio into text.",
           "src.mcp_servers.stt", ("freellmapi", "omniroute"), (), False, 120000),
    Server("image", "Generate images",
           "Create an image from a text description.",
           "src.mcp_servers.image", ("freellmapi", "omniroute"), (), False, 210000),
    Server("video", "Generate video",
           "Create a video from a text description.",
           "src.mcp_servers.video", ("freellmapi", "omniroute"), (), False, 630000),
)


def _load_switches() -> dict[str, bool]:
    """Return the on/off switches. Missing file or broken file: all enabled."""
    try:
        raw = (bridge_dir() / "mcp.json").read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): bool(value) for key, value in data.items()}


def _write_switches(switches: dict[str, bool]) -> None:
    """Persist the switches atomically."""
    bridge_dir().mkdir(parents=True, exist_ok=True)
    tmp = bridge_dir() / "mcp.json.tmp"
    tmp.write_text(json.dumps(switches, indent=2), encoding="utf-8")
    tmp.replace(bridge_dir() / "mcp.json")


def _server_enabled(server: Server) -> bool:
    return _load_switches().get(server.id, server.default_on)


def states() -> list[dict]:
    """One dict per server: id, name, description, enabled, providers, ready, problem."""
    configured_names = set(configured())
    out: list[dict] = []
    for server in SERVERS:
        enabled = _server_enabled(server)
        ready = any(provider in configured_names for provider in server.providers)
        problem: str | None = "No router address and key saved. Run setup.bat routers." if enabled and not ready else None
        out.append({
            "id": server.id,
            "name": server.name,
            "description": server.description,
            "enabled": enabled,
            "providers": list(server.providers),
            "ready": ready,
            "timeout_ms": server.timeout_ms,
            "problem": problem,
        })
    return out


DESCRIPTOR_WARNING_TOKENS = 1000


def descriptor_size(name: str, descriptor: dict) -> dict:
    """Approximate serialized descriptor size; no model calls or tool invocation."""
    chars = len(json.dumps(descriptor, ensure_ascii=False, separators=(",", ":")))
    tokens = (chars + 3) // 4
    return {"name": name, "characters": chars, "estimated_tokens": tokens,
            "large": tokens >= DESCRIPTOR_WARNING_TOKENS}


@lru_cache(maxsize=32)
def _module_server(module: str):
    # Only modules from the built-in catalog are imported; tools are registered but never called.
    return importlib.import_module(module).server


async def states_with_descriptors() -> list[dict]:
    rows = await asyncio.to_thread(states)
    catalog = {server.id: server for server in SERVERS}
    for row in rows:
        try:
            server = await asyncio.to_thread(_module_server, catalog[row["id"]].module)
            tools = await server.list_tools()
            sizes = [descriptor_size(tool.name, tool.model_dump(mode="json", by_alias=True, exclude_none=True))
                     for tool in tools]
            row["descriptors"] = sorted(sizes, key=lambda item: item["estimated_tokens"], reverse=True)
            row["descriptor_tokens"] = sum(item["estimated_tokens"] for item in sizes)
        except Exception:
            row["descriptors"] = []
            row["descriptor_tokens"] = None
    return rows


def set_enabled(server_id: str, enabled: bool) -> None:
    """Flip one server's switch. KeyError for an unknown id."""
    ids = {server.id for server in SERVERS}
    if server_id not in ids:
        raise KeyError(server_id)
    switches = _load_switches()
    switches[server_id] = bool(enabled)
    _write_switches(switches)


def _mcp_config_file(provider: str) -> Path:
    return bridge_dir() / f"mcp-{provider}.json"


def _write_mcp_config(provider: str, servers: list[Server], replaces: list[str]) -> None:
    """Write the Claude Code MCP config file for one provider, atomically."""
    entries: dict[str, dict] = {}
    for server in servers:
        entries[f"claudebridge-{server.id}"] = {
            "command": sys.executable,
            "args": ["-m", server.module],
            "timeout": server.timeout_ms,
            "env": {"PYTHONPATH": str(ROOT)},
        }
    payload = {"mcpServers": entries}
    bridge_dir().mkdir(parents=True, exist_ok=True)
    tmp = _mcp_config_file(provider).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(_mcp_config_file(provider))


def claude_args(provider: str) -> list[str]:
    """Claude Code arguments for one provider.

    Writes ~/.claude-bridge/mcp-<provider>.json for every enabled, ready server
    that serves this provider, and returns the --mcp-config (and, when
    something is replaced, --disallowedTools) arguments. Empty when no server
    applies.
    """
    configured_names = set(configured())
    applicable = [server for server in SERVERS
                  if _server_enabled(server)
                  and any(p in configured_names for p in server.providers)
                  and provider in server.providers]
    if not applicable:
        return []

    replaces: list[str] = []
    seen: set[str] = set()
    for server in applicable:
        for name in server.replaces:
            if name not in seen:
                seen.add(name)
                replaces.append(name)

    _write_mcp_config(provider, applicable, replaces)

    args = [f"--mcp-config={_mcp_config_file(provider)}"]
    if replaces:
        args.append(f"--disallowedTools={','.join(replaces)}")
    return args


if __name__ == "__main__":
    print(json.dumps(claude_args(sys.argv[1])))
