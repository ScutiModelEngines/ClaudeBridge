"""Reads the report of Claude Code's /context command."""
from __future__ import annotations

import re
from decimal import Decimal

_COUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[kKmM]?"
_PERCENT = r"\d+(?:\.\d+)?"
_TOTALS = re.compile(
    rf"^\s*(?:[-*] )?\*{{0,2}}Tokens:\*{{0,2}}\s*({_COUNT})\s*/\s*({_COUNT})\s*\(({_PERCENT})%\)\s*$",
    re.MULTILINE | re.IGNORECASE,
)


def _tokens(value: str) -> int:
    multiplier = {"k": 1000, "m": 1_000_000}.get(value[-1].lower())
    number = value[:-1] if multiplier else value
    return int(Decimal(number.replace(",", "")) * (multiplier or 1))


def _context_rows(lines: list[str], columns: tuple[str, ...]):
    in_table = False
    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            if in_table:
                break
            continue
        cells = [cell.strip().strip("*").strip() for cell in line.strip("|").split("|")]
        if not in_table:
            in_table = tuple(cell.casefold() for cell in cells) == columns
            if in_table:
                yield cells
        elif len(cells) == len(columns):
            yield cells


def parse_context(text: str) -> dict | None:
    """Extract totals, category rows and reported files from Claude Code's context report."""
    totals = _TOTALS.search(text)
    if totals is None:
        return None
    lines = text[totals.end():].splitlines()
    category_rows = _context_rows(lines, ("category", "tokens", "percentage"))
    if next(category_rows, None) is None:
        return None
    categories = []
    for name, count, percent in category_rows:
        if name and re.fullmatch(_COUNT, count) and re.fullmatch(rf"{_PERCENT}%", percent):
            categories.append({"name": name, "tokens": _tokens(count), "percent": float(percent[:-1])})
    used, window, percent = totals.groups()
    context = {"used": _tokens(used), "window": _tokens(window), "percent": float(percent), "categories": categories}
    file_rows = _context_rows(lines, ("type", "path", "tokens"))
    if next(file_rows, None) is not None:
        instructions = []
        memory = []
        for kind, path, count in file_rows:
            if kind and path and re.fullmatch(_COUNT, count):
                files = memory if kind.casefold() in {"automem", "teammem"} else instructions
                files.append(path.strip("`"))
        context.update(instructions=list(dict.fromkeys(instructions)), memory_files=list(dict.fromkeys(memory)))
    return context
