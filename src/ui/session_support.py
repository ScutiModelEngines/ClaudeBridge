"""Session records and small process/model helpers shared by the web runner."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from time import time

from src.freemodels_choices import PUBLIC_MODELS, is_public_model
from src.mcp_servers.router_settings import bridge_dir
from src.providers import api_providers
from src.ui.events import MapState, with_attachment_note
from src.ui.session_policy import DEFAULT_COMPACT, claude_dir

_LOG = logging.getLogger("src.ui.runner")
Launcher = Callable[[list[str], dict[str, str], str], Awaitable[asyncio.subprocess.Process]]
_REPLAY_EVENTS = {"waiting", "message", "tool_use", "tool_result", "media", "todos", "usage", "background", "context"}
_DIRECT_ROUTERS = ("freellmapi", "omniroute")
_ROUTERS = (*_DIRECT_ROUTERS, "freemodels")


class OpenIds(tuple):
    """Ids a picker lists, plus every well-formed FreeRouter id: named models come from its live list."""

    def __contains__(self, item: object) -> bool:
        return tuple.__contains__(self, item) or is_public_model(item)


FREEMODELS_MODELS = OpenIds(PUBLIC_MODELS)
FREEMODELS_LABELS = dict(PUBLIC_MODELS)
FREEMODELS_BY_TIER = {"haiku": "freemodels-light", "sonnet": "freemodels-standard",
                      "opus": "freemodels-heavy", "fable": "freemodels-extreme"}
FREEMODELS_TIER = {model: tier for tier, model in FREEMODELS_BY_TIER.items()}
# API key providers of providers.json: ids in file order, with the table entries that name them.
_API_TABLE = api_providers()
_API = tuple(_API_TABLE)
PROVIDERS = ("freemodels", "codex", "claude", *_DIRECT_ROUTERS, *_API)
# Written into conversation records. FreeRouter keeps its former name there, so older conversations still match.
_ORIGIN_NAMES = {"freellmapi": "FreeLLMAPI", "omniroute": "OmniRoute", "freemodels": "FreeModels",
                 **{provider_id: entry["name"] for provider_id, entry in _API_TABLE.items()}}


def mark_origin(provider: str, claude_session_id: str | None) -> None:
    """Records the router a conversation ran on, as cli.bat does, so the saved-conversation list knows it started
    here (a router model is not a GPT model, so the list cannot tell otherwise). Blocking; a missing file is skipped."""
    name = _ORIGIN_NAMES.get(provider)
    if not name or not claude_session_id:
        return
    for transcript in claude_dir("projects").glob(f"*/{claude_session_id}.jsonl"):
        folder = transcript.with_suffix("") / "ccb-providers"
        try:
            if not (folder / "origin").exists():
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "origin").write_text(name, encoding="utf-8")
        except OSError:
            pass


def record_answer(folder: Path | None, claude_session_id: str, name: str, uuid: str,
                  model: str) -> Path | None:
    """Writes the origin file and one answer's provider and model, as the provider-picker mod does in cli.bat
    sessions. Returns the conversation's record folder for the next call. Blocking; never raises."""
    try:
        if folder is None:
            transcript = next(claude_dir("projects").glob(f"*/{claude_session_id}.jsonl"), None)
            if transcript is None:
                return None
            folder = transcript.with_suffix("") / "ccb-providers"
        folder.mkdir(parents=True, exist_ok=True)
        if not (folder / "origin").exists():
            (folder / "origin").write_text(name, encoding="utf-8")
        (folder / f"{uuid}.json").write_text(json.dumps({"provider": name, "model": model}), encoding="utf-8")
    except OSError:
        pass
    return folder


def add_answer(worked: list[dict], source: str, model: str, rate: object) -> None:
    """One entry per source and model; its rate is the average of the answers that had one."""
    entry = next((each for each in worked if (each["source"], each["model"]) == (source, model)), None)
    if entry is None:
        entry = {"source": source, "model": model, "tokens_per_s": None, "samples": 0}
        worked.append(entry)
    if isinstance(rate, (int, float)) and rate > 0:
        if entry["samples"]:  # one answer has no range
            entry["min"] = min(entry.get("min", entry["tokens_per_s"]), rate)
            entry["max"] = max(entry.get("max", entry["tokens_per_s"]), rate)
        total = (entry["tokens_per_s"] or 0) * entry["samples"] + rate
        entry["samples"] += 1
        entry["tokens_per_s"] = round(total / entry["samples"], 1)


TURNS_FILE = "ccb-turns.jsonl"


def record_turn(claude_session_id: str, uuid: str, done: dict) -> None:
    """Saves the closing line of one turn (times, provider, models, speeds; no text) under the transcript row of its
    last answer, so `saved_history` can show it again. Blocking; never raises."""
    try:
        for transcript in claude_dir("projects").glob(f"*/{claude_session_id}.jsonl"):
            folder = transcript.with_suffix("")
            folder.mkdir(exist_ok=True)
            with (folder / TURNS_FILE).open("a", encoding="utf-8") as file:
                file.write(json.dumps({"uuid": uuid, "done": done}) + "\n")
    except OSError:
        pass


@dataclass
class Session:
    id: str
    title: str
    cwd: str
    provider: str
    model: str
    effort: str
    permission_mode: str
    state: str
    created: float
    last_activity: float
    cost_usd: float
    claude_session_id: str | None
    auto: bool = False  # the Light tier picks the tier of each prompt
    auto_compact: int = DEFAULT_COMPACT
    project: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    checkpoint: dict = field(default_factory=dict)



@dataclass
class _ActiveSession:
    session: Session
    ring: deque[dict]
    history: list[dict] = field(default_factory=list)
    process: asyncio.subprocess.Process | None = None
    reader: asyncio.Task[None] | None = None
    mapping: MapState = field(default_factory=MapState)
    model_id: str = ""  # what the CLI runs for the session's tier
    operations: asyncio.Lock = field(default_factory=asyncio.Lock)
    restore_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    writer: asyncio.Lock = field(default_factory=asyncio.Lock)
    persistence: asyncio.Lock = field(default_factory=asyncio.Lock)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: set[asyncio.Queue[dict | None]] = field(default_factory=set)
    permissions: dict[str, dict] = field(default_factory=dict)
    refreshing_context: bool = False
    compacted_at: float | None = None
    context_due: bool = False
    compacting: bool = False
    loop_interrupt: bool = False
    turn_metrics: dict = field(default_factory=dict)
    worked: list[dict] = field(default_factory=list)  # FreeRouter: sources and models that answered this turn, first answer first
    answer_uuid: str | None = None  # transcript row of this turn's last text answer
    edit_candidates: dict = field(default_factory=dict)
    shared_transcript: Path | None = None
    seq: int = 0
    closed: bool = False
    reload_notice: bool = False
    fork: bool = False  # the first start copies the resumed conversation instead of continuing it
    fork_of: str | None = None  # until the copy has its own id, the session still carries this one
    history_pending: bool = False
    auto_title: bool = False  # the name is cut from a request; a model or the user may still give a better one
    title_source: str = ""
    title_tries: int = 0
    naming: asyncio.Task[None] | None = None
    resume_at: str | None = None  # the next start drops the conversation after this answer
    records: tuple[str, Path | None] = ("", None)  # claude session id and its ccb-providers folder
    queue: list[dict] = field(default_factory=list)  # messages to send one by one after the turn
    steering: dict[str, dict] = field(default_factory=dict)  # written into the turn, not yet read by Claude Code
    followup: bool = False  # the turn ended first: what is left in `steering` starts a turn of its own
    draining: asyncio.Task[None] | None = None

    def answered(self, source: str, model: str, rate: object) -> None:
        add_answer(self.worked, source, model, rate)
        if isinstance(rate, (int, float)) and rate > 0:
            self.emit({"type": "speed", "model": model, "tokens_per_s": rate}, touch=False)

    def waiting(self) -> None:
        """Tells the browser which messages have not reached Claude yet."""
        self.emit({"type": "waiting", "items": [
            {"id": key, "text": item["text"], "mode": mode}
            for mode, items in (("steer", self.steering.items()), ("queue", ((i["id"], i) for i in self.queue)))
            for key, item in items]}, touch=False)

    def drop_steering(self) -> None:
        """The process that held these messages is gone."""
        self.followup = False
        if self.steering:
            self.steering.clear()
            self.waiting()

    def shown(self, text: str, attachments: list[dict] | None, **extra) -> None:
        """Claude Code does not echo a typed turn as a message, so the event stream carries it (replay after a reload)."""
        blocks = [{"type": "text", "text": with_attachment_note(text, [item["name"] for item in attachments or ()])}]
        for item in attachments or ():
            block = item.get("block") or {}
            if block.get("type") == "image":
                source = block.get("source")
                source = source if isinstance(source, dict) else {}
                blocks.append({"type": "attachment", "name": item["name"],
                               "media_type": source.get("media_type", "image/png"), "data": source.get("data", "")})
            elif block.get("type") == "text":
                raw = str(block.get("text", ""))
                prefix = f"File {item['name']}:\n```\n"
                body = raw[len(prefix):-4] if raw.startswith(prefix) and raw.endswith("\n```") else raw
                blocks.append({"type": "attachment", "name": item["name"], "media_type": "text/plain", "text": body})
        self.emit({"type": "message", "message_id": f"user-{self.seq + 1}", "role": "user",
                   "blocks": blocks, "sent_at": time(), **extra})

    def emit(self, event: dict, *, touch: bool = True) -> None:
        self.seq += 1
        if touch:
            self.session.last_activity = time()
        event = {**event, "session_id": self.session.id, "seq": self.seq}
        if self.ring and len(self.ring) == self.ring.maxlen and self.ring[0]["type"] in _REPLAY_EVENTS:
            self.history.append(self.ring[0])
        self.ring.append(event)
        for subscriber in self.subscribers:
            subscriber.put_nowait(event)

    def status(self, state: str, *, force: bool = False) -> None:
        if self.session.state == state and not force:
            return
        if self.session.state in ("idle", "stopped", "error"):
            self.worked, self.answer_uuid = [], None  # a new turn starts its own list
        self.session.state = state
        if state in ("stopped", "error") and self.session.checkpoint.get("outcome") == "in_progress":
            self.session.checkpoint.update(at=time(), outcome="interrupted")
        if state in ("idle", "stopped", "error"):
            self.finished.set()
        else:
            self.finished.clear()
        _LOG.info("session %s state %s", self.session.id, state)
        self.emit({"type": "status", "state": state,
                   "started_at": None if self.finished.is_set() else self.mapping.turn_started_at})

    def metadata(self) -> None:
        session = self.session
        self.emit({"type": "session", "title": session.title, "cwd": session.cwd,
                   "provider": session.provider, "model": session.model, "effort": session.effort,
                   "permission_mode": session.permission_mode, "claude_session_id": session.claude_session_id,
                   "auto": session.auto, "auto_compact": session.auto_compact, "project": session.project,
                   "metrics": dict(session.metrics), "checkpoint": dict(session.checkpoint)})

    async def write(self, line: dict) -> None:
        async with self.writer:
            process = self.process
            if process is None or process.stdin is None:
                raise ValueError("Session process is unavailable")
            process.stdin.write(json.dumps(line).encode("utf-8") + b"\n")
            await process.stdin.drain()


async def _launch(argv: list[str], env: dict[str, str], cwd: str) -> asyncio.subprocess.Process:
    executable = "claude.exe" if os.name == "nt" else "claude"
    path = await asyncio.to_thread(shutil.which, executable)
    if path is None:
        raise FileNotFoundError("Claude Code executable was not found")
    return await asyncio.create_subprocess_exec(
        path, *argv[1:], env=env, cwd=cwd, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=16 * 1024 * 1024,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )

def codex_window(tiers: dict[str, str]) -> int | None:
    """Smallest usable context window of the tier models, from the model list Codex cached; None if one is unknown."""
    for cache in (bridge_dir() / "models_cache.json", Path.home() / ".codex" / "models_cache.json"):
        try:
            known = {entry["slug"]: entry for entry in json.loads(cache.read_bytes())["models"]}
        except (OSError, ValueError, KeyError, TypeError):
            continue
        sizes = []
        for model in set(tiers.values()):
            entry = known.get(model)
            if not entry or not entry.get("context_window"):
                return None
            sizes.append(int(entry["context_window"] * (entry.get("effective_context_window_percent") or 100) / 100))
        return min(sizes) if sizes else None
    return None

def _kill(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass


def _restored_context(checkpoint: dict, compacted_at: float | None) -> dict | None:
    context = checkpoint.get("context")
    if not isinstance(context, dict) or not context.get("window"):
        return None
    return {"type": "context", **context, "compacted_at": compacted_at}
