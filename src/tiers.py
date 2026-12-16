"""Which GPT model stands in for each Claude tier: models.default.json, overridden by models.json."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_ID = re.compile(r"gpt-[A-Za-z0-9._-]+")


def load_tiers(root: Path = ROOT) -> dict[str, str]:
    """Return tier to model id. A missing or broken file, or a bad id, is skipped. Blocking.
    Reads the same keys as tools/models.ps1: defaults first, then valid models.json overrides of those keys."""
    try:
        shipped = json.loads((root / "models.default.json").read_text(encoding="utf-8-sig"))
        tiers = {tier: model for tier, model in shipped.items()
                 if isinstance(model, str) and MODEL_ID.fullmatch(model)}
    except (OSError, AttributeError, ValueError):
        tiers = {}
    try:
        # utf-8-sig: Windows editors may add a byte order mark
        saved = json.loads((root / "models.json").read_text(encoding="utf-8-sig"))
        for tier in tiers:
            model = saved.get(tier) if isinstance(saved, dict) else None
            if isinstance(model, str) and MODEL_ID.fullmatch(model):
                tiers[tier] = model
    except (OSError, AttributeError, ValueError):
        pass
    return tiers
