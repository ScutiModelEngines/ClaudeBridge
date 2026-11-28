"""Tells whether a running bridge still matches the code on disk."""
from __future__ import annotations

import hashlib
from pathlib import Path

SOURCE = Path(__file__).parent


def fingerprint(folder: Path = SOURCE) -> str:
    """A short hash of the names and contents of the Python files in `folder`. Blocking: reads them."""
    digest = hashlib.sha256()
    for path in sorted(folder.glob("*.py")):
        digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:12]
