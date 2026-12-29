"""MCP server marketplace: offline catalog of awesome-mcp-servers and launch config extraction from a repo README."""
from __future__ import annotations

import json
import re
import shlex
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import own_servers
from .router_settings import bridge_dir

CATALOG_URL = "https://raw.githubusercontent.com/punkpeye/awesome-mcp-servers/main/README.md"
README_URL = "https://raw.githubusercontent.com/{repo}/HEAD/README.md"
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*")
_ENTRY = re.compile(r"^- \[([^\]]+)\]\((https?://github\.com/[^)\s]+)\)(.*)$")
_BADGE = re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)")
_FLAGS = {"🎖️", "🎖", "🐍", "📇", "🏎️", "🏎", "🦀", "#️⃣", "☕", "🌊", "💎", "☁️", "☁", "🏠", "📟", "🍎", "🪟", "🐧"}
_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_LAUNCH = re.compile(r"(?:^|[`\n])\s*((?:npx|bunx|uvx|pipx run|pnpm dlx)\s+[^\n`|;&<>]+)")
_URL = re.compile(r"https?://[^\s`'\"<>)\]]+")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_HEADER = re.compile(r"[A-Za-z0-9-]+")
_PLACEHOLDER = re.compile(r"your|xxx|<|>|changeme|replace|example|\.\.\.|^\s*$|^\$|_here$|^sk-\.", re.IGNORECASE)
_SECRET_NAME = re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b")
_SECRET_SUFFIX = re.compile(r"(?:API_KEY|_KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|_PAT)$")
_BEARER = re.compile(r"\bauthorization\b|\bbearer\b", re.IGNORECASE)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30, follow_redirects=True)


def cache_file() -> Path:
    return bridge_dir() / "mcp-catalog.json"


def _category(line: str) -> str:
    text = re.sub(r"<a [^>]*></a>", "", line[4:])
    return re.sub(r"^[^A-Za-z0-9]+", "", text).strip()


def parse_catalog(markdown: str) -> list[dict]:
    servers: list[dict] = []
    category = ""
    inside = False
    for raw in markdown.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            inside = line == "## Server Implementations"
            continue
        if not inside:
            continue
        if line.startswith("### "):
            category = _category(line)
            continue
        match = _ENTRY.match(line)
        if not match:
            continue
        title, url, rest = match.groups()
        path = re.sub(r"[?#].*$", "", url.split("github.com/", 1)[1]).strip("/").split("/")
        if len(path) < 2:
            continue
        repo = f"{path[0]}/{re.sub(r'\.git$', '', path[1])}"
        rest = _BADGE.sub("", rest).strip()
        parts = re.split(r"\s+-\s+", rest, maxsplit=1)
        flags = [token for token in parts[0].split() if token in _FLAGS] if len(parts) == 2 else []
        description = parts[1].strip() if len(parts) == 2 else ""
        servers.append({"repo": repo, "name": title.strip(), "url": url, "description": description,
                        "category": category, "flags": flags})
    return servers


def cached() -> dict | None:
    try:
        data = json.loads(cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("servers"), list):
        return None
    return data


async def _download(url: str) -> str:
    async with _client() as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text


async def refresh() -> dict:
    servers = parse_catalog(await _download(CATALOG_URL))
    if not servers:
        raise ValueError("The MCP catalog is empty or changed its format.")
    data = {"fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "servers": servers}
    bridge_dir().mkdir(parents=True, exist_ok=True)
    tmp = cache_file().with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(cache_file())
    return data


async def browse(q: str = "", category: str = "", limit: int = 100) -> dict:
    data = cached()
    if data is None:
        data = await refresh()
    servers = data["servers"]
    tokens = [token.casefold() for token in q.split() if token]
    picked = []
    for server in servers:
        if category and server.get("category") != category:
            continue
        if tokens:
            haystack = " ".join(str(server.get(key, "")) for key in ("name", "repo", "description", "category")).casefold()
            if not all(token in haystack for token in tokens):
                continue
        picked.append(server)
    return {"categories": sorted({server.get("category", "") for server in servers if server.get("category")}),
            "servers": picked[:limit], "total": len(picked), "fetched_at": data["fetched_at"]}


def _config_entry(data: object) -> dict | None:
    if isinstance(data, dict):
        servers = data.get("mcpServers")
        if isinstance(servers, dict):
            for value in servers.values():
                if isinstance(value, dict) and ("command" in value or "url" in value or "serverUrl" in value):
                    return value
        for value in data.values():
            found = _config_entry(value)
            if found:
                return found
        if "command" in data or "url" in data or "serverUrl" in data:
            return data
    elif isinstance(data, list):
        for value in data:
            found = _config_entry(value)
            if found:
                return found
    return None


def _env_secrets(env: object) -> dict[str, str]:
    if not isinstance(env, dict):
        return {}
    secrets = {}
    for key, value in env.items():
        text = str(value) if isinstance(value, (str, int, float)) else ""
        if isinstance(key, str) and _VARIABLE.fullmatch(key):
            secrets[key] = "" if _PLACEHOLDER.search(text) else text
    return secrets


def _header_secrets(headers: object) -> dict[str, str]:
    if not isinstance(headers, dict):
        return {}
    secrets = {}
    for key, value in headers.items():
        text = str(value) if isinstance(value, (str, int, float)) else ""
        if isinstance(key, str) and _HEADER.fullmatch(key):
            secrets[key] = "" if _PLACEHOLDER.search(text) else text
    return secrets


def _from_entry(entry: dict) -> dict | None:
    command = entry.get("command")
    if isinstance(command, str) and command.strip():
        args = entry.get("args")
        args = [str(arg) for arg in args if isinstance(arg, (str, int, float))] if isinstance(args, list) else []
        return {"kind": "command", "command": command.strip(), "args": args, "secrets": _env_secrets(entry.get("env"))}
    url = entry.get("url") or entry.get("serverUrl")
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        kind = "sse" if entry.get("type") == "sse" or url.rstrip("/").endswith("/sse") else "http"
        return {"kind": kind, "url": url.strip(), "secrets": _header_secrets(entry.get("headers"))}
    return None


def _from_json(text: str) -> dict | None:
    for block in _BLOCK.findall(text):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        entry = _config_entry(data)
        if entry:
            fields = _from_entry(entry)
            if fields:
                return fields
    return None


def _from_text(text: str) -> dict | None:
    for found in _LAUNCH.finditer(text):
        line = found.group(1).strip().rstrip(".,)")
        if not any(word in line.lower() for word in ("mcp", "server", "agent")):
            continue
        try:
            tokens = shlex.split(line)
        except ValueError:
            continue
        tokens = [token for token in tokens if token and not token.startswith("<")]
        if len(tokens) < 2:
            continue
        command, args = tokens[0], tokens[1:]
        if command == "npx" and "-y" not in args and "--yes" not in args:
            args = ["-y", *args]
        return {"kind": "command", "command": command, "args": args, "secrets": {}}
    for url in _URL.findall(text):
        cleaned = url.rstrip(".,);")
        if cleaned.rstrip("/").endswith(("/mcp", "/sse")):
            kind = "sse" if cleaned.rstrip("/").endswith("/sse") else "http"
            return {"kind": kind, "url": cleaned, "secrets": {}}
    return None


def _secret_names(text: str, limit: int = 3) -> list[str]:
    names: list[str] = []
    for match in _SECRET_NAME.finditer(text):
        name = match.group(0)
        if _SECRET_SUFFIX.search(name) and name not in names:
            names.append(name)
            if len(names) >= limit:
                break
    return names


def _hint_secrets(fields: dict, text: str) -> dict:
    """Secret names from the README when the config block names none."""
    if fields["secrets"]:
        return fields
    if fields["kind"] == "command":
        fields["secrets"] = {name: "" for name in _secret_names(text)}
    elif _BEARER.search(text):
        fields["secrets"] = {"Authorization": ""}
    return fields


def extract_config(text: str) -> dict | None:
    """Launch fields guessed from a repo README: JSON config block, then a launch command, then an http URL."""
    fields = _from_json(text) or _from_text(text)
    return _hint_secrets(fields, text) if fields else None


async def propose(repo: str, taken: set[str]) -> dict:
    """The prefill for connecting one repo. `added` is true when no values are needed and it can be saved as is."""
    if not REPO.fullmatch(repo) or ".." in repo:
        raise ValueError("Expected a repo name like owner/name.")
    name = own_servers.free_name(repo.rsplit("/", 1)[-1], taken)
    repo_url = f"https://github.com/{repo}"
    try:
        text = await _download(README_URL.format(repo=repo))
    except (httpx.HTTPError, OSError):
        text = ""
    fields = extract_config(text) if text else None
    if fields is not None:
        try:  # check names and shape; placeholders become dummy values only for the check
            own_servers.checked({**fields, "secrets": {key: value or "x" for key, value in fields["secrets"].items()}})
        except (ValueError, OSError):
            fields = None
    complete = fields is not None and all(fields["secrets"].values())
    return {"name": name, "repo": repo, "repo_url": repo_url, "fields": fields, "complete": complete}
