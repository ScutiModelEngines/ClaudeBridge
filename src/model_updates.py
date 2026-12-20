"""Which tier models have a newer version in a model catalog. Pure: no I/O.

A model id is its name tokens plus a version (`gpt-6.2-sol`: name gpt, sol; version 6.2; `claude-opus-5-5`:
name claude, opus; version 5.5) and maybe an 8-digit date. The same model is the same name tokens; newer
is a higher version, or, with equal versions, a later date when both ids have one.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

_DATE = re.compile(r"\d{8}")
_VERSION = re.compile(r"\d+(?:\.\d+)*")


def _parse(model_id: str) -> tuple[tuple[str, ...], tuple[int, ...], int | None]:
    names: list[str] = []
    version: list[int] = []
    date = None
    for token in model_id.split("-"):
        if _DATE.fullmatch(token):
            date = int(token)
        elif _VERSION.fullmatch(token):
            version.extend(int(part) for part in token.split("."))
        else:
            names.append(token.lower())
    return tuple(names), tuple(version), date


def newer_model(current: str, catalog: Iterable[str]) -> str | None:
    """The newest catalog id of the same model as `current` when it beats `current`, else None."""
    names, version, date = _parse(current)
    if not version:
        return None
    best = None
    for candidate in catalog:
        c_names, c_version, c_date = _parse(candidate)
        if c_names != names or not c_version:
            continue
        if c_version > version or (c_version == version and date and c_date and c_date > date):
            # Among equal versions an undated alias beats a dated snapshot.
            rank = (c_version, c_date is None, c_date or 0)
            if best is None or rank > best[0]:
                best = (rank, candidate)
    return best[1] if best else None


def updates(tiers: dict[str, str], catalog: Iterable[str]) -> dict[str, str]:
    """{tier: newer id} for each tier whose model has a newer version in the catalog."""
    ids = list(catalog)
    return {tier: found for tier, model in tiers.items() if (found := newer_model(model, ids))}
