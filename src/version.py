"""Tells whether a running bridge still matches the code on disk."""
from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path

SOURCE = Path(__file__).parent


def release_version() -> str:
    try:
        with (SOURCE.parent / "pyproject.toml").open("rb") as project:
            return tomllib.load(project)["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return "unknown"


def fingerprint(folder: Path = SOURCE) -> str:
    """A short hash of what a running bridge loaded once: the Python files under `folder` and the providers.json
    beside it. Blocking: reads them."""
    digest = hashlib.sha256()
    table = folder.parent / "providers.json"
    for path in [*sorted(folder.rglob("*.py")), *([table] if table.is_file() else [])]:
        digest.update(path.relative_to(folder.parent).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:12]
