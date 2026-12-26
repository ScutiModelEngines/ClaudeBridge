"""The folder of a session: one on this computer, or one reached over SSH written as
forge://<connection>/workspace/<path>, where /workspace stands for the folder of that connection. Pure."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

SCHEME = "forge://"
WORKSPACE = PurePosixPath("/workspace")
SANDBOX_NAME = re.compile(r"[a-z][a-z0-9-]{1,30}")  # NAME_RE of Forge


@dataclass(frozen=True)
class Place:
    sandbox: str
    path: str

    @property
    def uri(self) -> str:
        return f"{SCHEME}{self.sandbox}{self.path}"


def is_sandbox(cwd: str) -> bool:
    return cwd.startswith(SCHEME)


def parse(cwd: str) -> Place:
    """ValueError when it does not name a folder inside a sandbox's workspace."""
    name, slash, rest = cwd.removeprefix(SCHEME).partition("/")
    path = PurePosixPath("/" + rest) if slash else WORKSPACE
    if (not is_sandbox(cwd) or not SANDBOX_NAME.fullmatch(name) or not path.is_relative_to(WORKSPACE)
            or ".." in path.parts or "\0" in cwd):
        raise ValueError("Not a folder of an SSH connection.")
    return Place(name, str(path))


def canonical(cwd: str) -> str:
    """Blocking for a folder on this computer."""
    return parse(cwd).uri if is_sandbox(cwd) else str(Path(cwd).resolve())


def folder_name(cwd: str) -> str:
    if not is_sandbox(cwd):
        return Path(cwd).name
    try:
        place = parse(cwd)
    except ValueError:
        return cwd
    return place.sandbox if place.path == str(WORKSPACE) else PurePosixPath(place.path).name
