"""Packs this PC's API keys and settings for the server version: uv run python -m tools.server_data <data.tgz>

The keys are unlocked with DPAPI and locked again with a new secret.key inside the package, which install.sh unpacks.
Whoever has the package has the keys: delete it after use. Logins and conversations are not in it. Prints names only.
"""
import io
import json
import sys
import tarfile
import tempfile
from pathlib import Path

from src import key_file
from src.bridge_folder import bridge_dir
from src.protected_keys import unprotect
from src.tiers import ROOT
from src.ui.providers.provider_ids import API_PROVIDERS

BRIDGE = "home/.claude-bridge"


def packed_routers(entries: dict, folder: Path) -> tuple[dict, list[str]]:
    """The entries the bridge uses, locked with the key file of `folder`, and the names of keys that stay locked."""
    result, lost = {}, []
    for name in ("freemodels", *API_PROVIDERS):
        if not isinstance(entries.get(name), dict):
            continue
        entry = dict(entries[name])
        if entry.get("key"):
            key = unprotect(entry.pop("key"))
            if key:
                entry["key"] = key_file.protect(key, folder)
            else:
                lost.append(name)
        result[name] = entry
    return result, lost


def pack(target: Path) -> None:
    source = bridge_dir()
    files: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as temp:
        entries = json.loads((source / "routers.json").read_text(encoding="utf-8-sig"))
        routers, lost = packed_routers(entries, Path(temp))
        files[f"{BRIDGE}/routers.json"] = json.dumps(routers).encode()
        files[f"{BRIDGE}/{key_file.NAME}"] = (Path(temp) / key_file.NAME).read_bytes()
    for path, name in ((source / "mcp.json", f"{BRIDGE}/mcp.json"),
                       (source / "default-models.json", f"{BRIDGE}/default-models.json"),
                       (ROOT / "models.json", "config/models.json"),
                       (ROOT / "claude-models.json", "config/claude-models.json")):
        if path.is_file():
            files[name] = path.read_bytes()
    with tarfile.open(target, "w:gz") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(content), 0o600
            archive.addfile(info, io.BytesIO(content))
    print("Keys:", ", ".join(name for name, entry in routers.items() if entry.get("key")) or "none")
    if lost:
        print("Could not be unlocked:", ", ".join(lost))
    print("Not used by ClaudeBridge any more, left out:", ", ".join(sorted(entries.keys() - routers.keys())) or "none")
    print("Files:", ", ".join(files))


if __name__ == "__main__":
    pack(Path(sys.argv[1]))
