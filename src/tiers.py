"""Which GPT model stands in for each Claude tier: models.default.json, overridden by models.json."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_ID = re.compile(r"gpt-[A-Za-z0-9._-]+")


def load_tiers(root: Path = ROOT) -> dict[str, str]:
    """Return tier to model id. A missing or broken file, or a bad id, is skipped. Blocking."""
    tiers: dict[str, str] = {}
    for name in ("models.default.json", "models.json"):
        try:
            # utf-8-sig: Windows editors may add a byte order mark
            saved = json.loads((root / name).read_text(encoding="utf-8-sig"))
            tiers.update({tier: model for tier, model in saved.items()
                          if isinstance(model, str) and MODEL_ID.fullmatch(model)})
        except (OSError, AttributeError, ValueError):
            continue
    return tiers
