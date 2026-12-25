"""The folders of a sandbox, for the folder dialog."""
from __future__ import annotations

from src.errors import BridgeError
from src.ui.sandbox.connection import ask
from src.ui.sandbox.place import Place, parse


async def listing(start: str, name: str = "") -> dict:
    """Shaped as src/server/folders.py: the folders inside `start`; with `name`, that folder is made first."""
    try:
        place = parse(start)
    except ValueError as error:
        raise BridgeError(400, str(error)) from None
    if name and (name != name.strip() or name.startswith(".") or any(sign in name for sign in "/\\\0") or len(name.encode()) > 200):
        raise BridgeError(400, "Use a folder name without slashes and without a dot at the start.")
    answer, _ = await ask(place, "folders", name=name)
    try:
        here = parse(Place(place.sandbox, answer["path"]).uri)
        parent = parse(Place(place.sandbox, answer["parent"]).uri).uri if answer["parent"] else None
        inside = [str(each) for each in answer["folders"]]
    except (KeyError, TypeError, ValueError):
        raise BridgeError(502, "Unexpected answer from the sandbox.") from None
    return {"path": here.uri, "parent": parent, "folders": [{"name": each, "path": f"{here.uri}/{each}"} for each in inside]}
