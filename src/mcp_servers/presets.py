"""Ready-made entries for MCP servers of other apps. A new one is one entry in PRESETS."""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Preset:
    id: str
    name: str
    description: str
    launcher: Callable[[], Path]
    setup: str  # what to do while the launcher is missing

    def ready(self) -> bool:
        return self.launcher().is_file()

    def entry(self) -> dict:
        return {"command": "cmd.exe", "args": ["/c", str(self.launcher())]}


def _roblox_launcher() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Roblox" / "mcp.bat"


PRESETS: tuple[Preset, ...] = (
    Preset("roblox-studio", "Roblox Studio",
           "Read and change any place you can open in Studio: scripts, models, Luau code and playtests.",
           _roblox_launcher,
           "In Roblox Studio, open Assistant > ... > Manage MCP Servers and turn on Enable Studio as MCP server."),
)


def available() -> tuple[Preset, ...]:
    """The launchers are Windows files."""
    return PRESETS if os.name == "nt" else ()
