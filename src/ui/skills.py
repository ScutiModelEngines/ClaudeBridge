"""Claude Code skills available to the web UI slash menu."""
from __future__ import annotations

import json
import re
from pathlib import Path

from src.ui.conversations.conversation_files import claude_dir

_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
_SKILL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")


def _frontmatter(path: Path) -> dict[str, str]:
    try:
        with path.open(encoding="utf-8", errors="replace") as stream:
            text = stream.read(65536)
    except OSError:
        return {}
    text = text.lstrip("﻿").replace("\r\n", "\n")
    match = _FRONTMATTER.match(text)
    if not match:
        return {}
    data: dict[str, str] = {}
    key = ""
    block = False
    for line in match.group(1).splitlines():
        if key and block and (not line.strip() or line[:1] in (" ", "\t")):
            data[key] = f"{data[key]} {line.strip()}".strip()
            continue
        block = False
        pair = re.match(r"^([A-Za-z0-9_-]+):[ \t]*(.*)$", line)
        if pair is None or line[:1] in (" ", "\t"):
            continue
        key, value = pair.groups()
        if value.strip() in ("|", ">", "|-", ">-", "|+", ">+"):
            data[key] = ""
            block = True
        else:
            data[key] = value.strip()
    return data


def _scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        quote, value = value[0], value[1:-1]
        value = value.replace("''", "'") if quote == "'" else value.replace('\\"', '"').replace("\\n", " ")
    return value.strip()


def _description(value: str) -> str:
    text = " ".join(_scalar(value).split())
    return text if len(text) <= 120 else text[:119].rstrip() + "…"


def _overrides() -> dict:
    try:
        data = json.loads((claude_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    overrides = data.get("skillOverrides") if isinstance(data, dict) else None
    return overrides if isinstance(overrides, dict) else {}


def _disabled(overrides: dict, name: str, folder: str) -> bool:
    value = overrides.get(name, overrides.get(folder))
    return value is False or (isinstance(value, str) and value.strip().lower() == "off")


def _add_root(root: Path, overrides: dict, seen: set[str], skills: list[dict]) -> None:
    if not root.is_dir():
        return
    try:
        entries = sorted(root.iterdir(), key=lambda entry: entry.name.casefold())
    except OSError:
        return
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if not entry.is_dir() or not (entry / "SKILL.md").is_file():
                continue
        except OSError:
            continue
        meta = _frontmatter(entry / "SKILL.md")
        name = _scalar(meta.get("name", "")) or entry.name
        if not _SKILL_NAME.fullmatch(name) or name in seen:
            continue
        if meta.get("user-invocable", "").strip().lower() == "false" or _disabled(overrides, name, entry.name):
            continue
        seen.add(name)
        skills.append({"name": name, "description": _description(meta.get("description", ""))})


def discover_skills(cwd: str | None = None) -> list[dict]:
    """Skill names and short descriptions from user, project ancestor and Claude.ai synced dirs."""
    config = claude_dir()
    overrides = _overrides()
    seen: set[str] = set()
    skills: list[dict] = []
    if cwd:
        try:
            base = Path(cwd).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            base = None
        if base is not None:
            if not base.is_dir():
                base = base.parent
            try:
                home = Path.home().resolve()
            except (OSError, RuntimeError):
                home = None
            for directory in (base, *base.parents):
                if directory != home:
                    _add_root(directory / ".claude" / "skills", overrides, seen, skills)
    _add_root(config / "skills", overrides, seen, skills)
    return sorted(skills, key=lambda skill: skill["name"].casefold())
