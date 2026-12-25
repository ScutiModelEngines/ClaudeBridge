"""The folders a browser can choose on the server: /projects and what is in it. Blocking."""
from __future__ import annotations

from pathlib import Path

from src.errors import BridgeError

ROOT = Path("/projects")


def listing(start: str, name: str = "", root: Path = ROOT) -> dict:
    """The folders inside `start`, or inside the root when `start` is not in it. With `name`, that folder is made first
    and the answer is its own listing."""
    root = root.resolve()
    folder = Path(start).resolve() if start else root
    if not folder.is_relative_to(root) or not folder.is_dir():
        folder = root
    try:
        if name:
            if name != name.strip() or name.startswith(".") or any(sign in name for sign in "/\\\0") or len(name.encode()) > 200:
                raise BridgeError(400, "Use a folder name without slashes and without a dot at the start.")
            folder = folder / name
            folder.mkdir()
        names = sorted((path.name for path in folder.iterdir() if path.is_dir() and not path.name.startswith(".")),
                       key=str.lower)
    except FileExistsError:
        raise BridgeError(409, f"{name} already exists.") from None
    except OSError:
        raise BridgeError(503, "Unable to open or make the folder.") from None
    return {"path": folder.as_posix(), "parent": None if folder == root else folder.parent.as_posix(),
            "folders": [{"name": each, "path": (folder / each).as_posix()} for each in names]}
