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

from . import own_servers, presets
from .router_settings import bridge_dir, configured

ROOT = Path(__file__).resolve().parent.parent.parent


PROVIDER = "freemodels"  # sessions that load every server; the others load those marked `everywhere`


@dataclass(frozen=True)
class Server:
    id: str
    name: str
    description: str
    module: str
    replaces: tuple[str, ...]
    default_on: bool = True
    timeout_ms: int = 90000
    everywhere: bool = False


SERVERS: tuple[Server, ...] = (
    Server("search", "Web search",
           "Search the web through FreeRouter.",
           "src.mcp_servers.search", ("WebSearch",), True),
    Server("rerank", "Rerank",
           "Order texts by how relevant they are to a query.",
           "src.mcp_servers.rerank", (), False),
    Server("decision", "Decisions",
           "Answer yes/no, choice and score questions with probabilities.",
           "src.mcp_servers.decision", (), False),
    Server("embeddings", "Text embeddings",
           "Turn text into embedding vectors for search and comparison.",
           "src.mcp_servers.embeddings", (), False),
    Server("tts", "Text to speech",
           "Speak text aloud as audio.",
           "src.mcp_servers.tts", (), False, 120000, True),
    Server("stt", "Speech to text",
           "Transcribe audio into text.",
           "src.mcp_servers.stt", (), False, 120000),
    Server("image", "Generate images",
           "Create an image from a text description.",
           "src.mcp_servers.image", (), False, 210000, True),
    Server("video", "Generate video",
           "Create a video from a text description.",
           "src.mcp_servers.video", (), False, 630000, True),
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
    """One dict per server, the built-in ones first: id, group, name, description, enabled, ready, problem."""
    ready = configured()
    out: list[dict] = []
    for server in SERVERS:
        enabled = _server_enabled(server)
        problem: str | None = "FreeRouter is not set up. Add it under Connections or run setup.bat routers." if enabled and not ready else None
        out.append({
            "id": server.id,
            "group": "built-in",
            "name": server.name,
            "description": server.description,
            "enabled": enabled,
            "ready": ready,
            "timeout_ms": server.timeout_ms,
            "problem": problem,
        })
    switches = _load_switches()
    for preset in presets.available():
        found = preset.ready()
        out.append({"id": preset.id, "group": "preset", "name": preset.name, "description": preset.description,
                    "enabled": switches.get(preset.id, False), "ready": found, "problem": None if found else preset.setup})
    out.extend({**row, "group": "own", "enabled": switches.get(row["id"], True)} for row in own_servers.rows())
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
        if row["id"] not in catalog:
            continue  # its tools are known only while it runs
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
    if server_id not in fixed_ids() | own_servers.load().keys():
        raise KeyError(server_id)
    switches = _load_switches()
    switches[server_id] = bool(enabled)
    _write_switches(switches)


def fixed_ids() -> set[str]:
    return {server.id for server in SERVERS} | {preset.id for preset in presets.PRESETS}


def add_own(name: object, fields: dict) -> None:
    set_enabled(own_servers.add(name, fields, fixed_ids()), True)


def remove_own(name: str) -> None:
    own_servers.remove(name)
    switches = _load_switches()
    if switches.pop(name, None) is not None:
        _write_switches(switches)


def _extra_entries() -> dict[str, dict]:
    """The presets and the user's own servers that are on, for every provider."""
    switches = _load_switches()
    entries = {preset.id: preset.entry() for preset in presets.available()
               if switches.get(preset.id, False) and preset.ready()}
    for name, entry in own_servers.load().items():
        if switches.get(name, True):
            entries[name] = own_servers.config_entry(name, entry)
    return entries


def _mcp_config_file(provider: str) -> Path:
    return bridge_dir() / f"mcp-{provider}.json"


def _write_mcp_config(provider: str, servers: list[Server], extra: dict[str, dict]) -> None:
    """Write the Claude Code MCP config file for one provider, atomically."""
    entries = dict(extra)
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


def claude_args(provider: str, only: list[str] | None = None) -> list[str]:
    """Claude Code arguments for one provider.

    Writes ~/.claude-bridge/mcp-<provider>.json with every
    enabled server of that provider, and returns the --mcp-config (and, when
    something is replaced, --disallowedTools) arguments. Empty when no server
    applies.

    `only` is a project profile's chosen subset (feature 14): the servers of this launch are the
    enabled ones intersected with it. It restricts a launch and never flips a saved switch, and an
    empty list still means "the profile chose none".
    """
    applicable = [server for server in SERVERS
                  if (provider == PROVIDER or server.everywhere) and _server_enabled(server)] if configured() else []
    extra = _extra_entries()
    if only is not None:
        wanted = set(only)
        applicable = [server for server in applicable if server.id in wanted]
        extra = {name: entry for name, entry in extra.items() if name in wanted}
    if not applicable and not extra:
        return []

    replaces: list[str] = []
    seen: set[str] = set()
    for server in applicable:
        for name in server.replaces:
            if name not in seen:
                seen.add(name)
                replaces.append(name)

    _write_mcp_config(provider, applicable, extra)

    args = [f"--mcp-config={_mcp_config_file(provider)}"]
    if replaces:
        args.append(f"--disallowedTools={','.join(replaces)}")
    return args


if __name__ == "__main__":
    from src.ui.project_profiles import find, identity_of
    profile = find(identity_of(sys.argv[2])) if len(sys.argv) > 2 else None
    print(json.dumps(claude_args(sys.argv[1], list(profile.mcps) if profile else None)))
