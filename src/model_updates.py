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


def sort_models(catalog: Iterable[str]) -> list[str]:
    """Same model together, newest version first."""
    def key(model: str):
        names, version, date = _parse(model)
        return names, tuple(-part for part in version), -(date or 0)
    return sorted(set(catalog), key=key)


def split_older(catalog: Iterable[str]) -> tuple[list[str], list[str]]:
    """(current, older): an id is older when the catalog has a higher version of the same model."""
    ids = sort_models(catalog)
    top: dict[tuple[str, ...], tuple[int, ...]] = {}
    for model in ids:
        names, version, _ = _parse(model)
        if version > top.get(names, ()):
            top[names] = version
    current, older = [], []
    for model in ids:
        names, version, _ = _parse(model)
        (current if not version or version >= top[names] else older).append(model)
    return current, older


def newest_with(catalog: Iterable[str], word: str) -> str | None:
    """The newest id whose name has `word` as a token (`opus` in claude-opus-5-5); an undated alias wins a tie."""
    best = None
    for model in catalog:
        names, version, date = _parse(model)
        if word in names and version:
            rank = (version, date is None, date or 0)
            if best is None or rank > best[0]:
                best = (rank, model)
    return best[1] if best else None
