"""Own headless Claude Code processes and their browser event streams."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import shutil
import sys
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from itertools import chain
from pathlib import Path
from time import time
from typing import TYPE_CHECKING
from uuid import uuid4

from src.mcp_servers.catalog import claude_args
from src.providers import api_providers
from src.ui.insights import context_summary, failure_class, predicted_percent
from src.ui.session_policy import (DEFAULT_COMPACT, session_prompt, compact_due, begin_checkpoint,
                                   finish_checkpoint, checkpoint_event, task_counts, conversation_path,
                                   conversation_state, mirror_conversation_state, COMPACT_THRESHOLDS, RUNTIME_DEFAULTS)
from src.tiers import ROOT, load_tiers
from src.ui.project import project_context
from src.ui.events import MapState, control_allow, control_deny, history_events, map_line, parse_context, rewind_point, typed_text, user_line

if TYPE_CHECKING:
    from src.ui.store import Store

Launcher = Callable[[list[str], dict[str, str], str], Awaitable[asyncio.subprocess.Process]]
_LOG = logging.getLogger(__name__)
_PROCESS_FIELDS = {"provider", "model", "effort", "permission_mode"}
_REPLAY_EVENTS = {"waiting", "message", "tool_use", "tool_result", "media", "todos", "usage", "background"}
# As the terminal band asks it: the Light tier says which tier fits a prompt. "auto" never picks Extreme.
_ROUTER_PROMPT = "\n".join((
    "You choose the model for a coding assistant request. Answer with one word only.",
    "haiku: a lookup, a short question, a rename or another trivial step.",
    "sonnet: ordinary coding, a normal bug fix, tests, documentation.",
    "opus: architecture, hard debugging, a large change across files, or high risk.",
))
_ROUTERS = ("freellmapi", "omniroute")
# API key providers of providers.json: ids in file order, with the table entries that name them.
_API_TABLE = api_providers()
_API = tuple(_API_TABLE)
PROVIDERS = ("codex", "claude", *_ROUTERS, *_API)
_ORIGIN_NAMES = {"freellmapi": "FreeLLMAPI", "omniroute": "OmniRoute",
                 **{provider_id: entry["name"] for provider_id, entry in _API_TABLE.items()}}


def mark_origin(provider: str, claude_session_id: str | None) -> None:
    """Records the router a conversation ran on, as cli.bat does, so the saved-conversation list knows it started
    here (a router model is not a GPT model, so the list cannot tell otherwise). Blocking; a missing file is skipped."""
    name = _ORIGIN_NAMES.get(provider)
    if not name or not claude_session_id:
        return
    for transcript in (Path.home() / ".claude" / "projects").glob(f"*/{claude_session_id}.jsonl"):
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
            transcript = next((Path.home() / ".claude" / "projects").glob(f"*/{claude_session_id}.jsonl"), None)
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


_GUARD_MOD = ROOT / "mods" / "session-guard"
_SWITCH_PROVIDER = ROOT / "tools" / "switch-provider.ps1"
# The task list of the Tasks block; cli.bat adds the same ask in its quiet view.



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


def _attached_note(attachments: list[dict] | None) -> str:
    return "\n\n[Attached: " + ", ".join(item["name"] for item in attachments) + "]" if attachments else ""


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
    edit_candidates: dict = field(default_factory=dict)
    shared_transcript: Path | None = None
    seq: int = 0
    closed: bool = False
    reload_notice: bool = False
    fork: bool = False  # the first start copies the resumed conversation instead of continuing it
    history_pending: bool = False
    resume_at: str | None = None  # the next start drops the conversation after this answer
    records: tuple[str, Path | None] = ("", None)  # claude session id and its ccb-providers folder
    queue: list[dict] = field(default_factory=list)  # messages to send one by one after the turn
    steering: dict[str, dict] = field(default_factory=dict)  # written into the turn, not yet read by Claude Code
    followup: bool = False  # the turn ended first: what is left in `steering` starts a turn of its own
    draining: asyncio.Task[None] | None = None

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
        self.emit({"type": "message", "message_id": f"user-{self.seq + 1}", "role": "user",
                   "blocks": [{"type": "text", "text": text + _attached_note(attachments)}], "sent_at": time(), **extra})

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
    auth_dir = Path(os.environ.get("BRIDGE_AUTH_DIR") or Path.home() / ".claude-bridge")
    for cache in (auth_dir / "models_cache.json", Path.home() / ".codex" / "models_cache.json"):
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


async def _router_variables(provider: str) -> dict[str, str | None]:
    if not await asyncio.to_thread(_SWITCH_PROVIDER.is_file):
        raise ValueError("Router provider script is missing.")
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_SWITCH_PROVIDER),
            "-Provider", provider, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
    except OSError:
        raise ValueError("Unable to run the router provider script.") from None
    output = asyncio.create_task(process.communicate())
    try:
        stdout, _ = await asyncio.wait_for(asyncio.shield(output), timeout=90)
    except (TimeoutError, asyncio.CancelledError) as error:
        _kill(process)
        await asyncio.gather(output, return_exceptions=True)
        if isinstance(error, TimeoutError):
            raise ValueError("Router provider script timed out.") from None
        raise
    try:
        answer = json.loads(stdout)
    except (ValueError, RecursionError):
        answer = None
    if isinstance(answer, dict):
        error = answer.get("error")
        if isinstance(error, str):
            raise ValueError(error)
        variables = answer.get("variables")
        if isinstance(variables, dict) and all(
            name and "=" not in name and "\0" not in name
            and (value is None or isinstance(value, str) and "\0" not in value)
            for name, value in variables.items()
        ):
            return variables
    raise ValueError("Invalid response from the router provider script.")


class SessionManager:
    def __init__(self, store: Store, launcher: Launcher | None = None, ring_size: int = 2000, history=None):
        self._store = store
        self._history = history  # claude_session_id -> saved transcript rows (blocking), or None
        self._launcher = launcher if launcher is not None else _launch
        self._ring_size = ring_size
        self._sessions: dict[str, _ActiveSession] = {}
        self._lifecycle = asyncio.Lock()
        self._shutting_down = False

    async def load(self) -> None:
        async with self._lifecycle:
            if self._shutting_down:
                return
            for entry in await self._store.sessions():
                try:
                    session = Session(**{**entry, "state": "stopped"})
                    strings = (session.id, session.title, session.cwd, session.provider, session.model,
                               session.effort, session.permission_mode)
                    if session.claude_session_id is not None:
                        strings += (session.claude_session_id,)
                    numbers = (session.created, session.last_activity, session.cost_usd)
                    if (not session.id or session.provider not in PROVIDERS
                            or any(not isinstance(value, str) for value in strings)
                            or any(type(value) not in (int, float) or not math.isfinite(value) for value in numbers)):
                        continue
                    for value in strings:
                        value.encode("utf-8")
                except (TypeError, UnicodeError, OverflowError):
                    continue
                if session.id not in self._sessions:
                    session.project = await asyncio.to_thread(project_context, session.cwd)
                    shared_path = await asyncio.to_thread(conversation_path, session.claude_session_id)
                    shared = {}
                    if shared_path:
                        shared = await asyncio.to_thread(conversation_state, shared_path)
                        if shared.get("auto_compact") in COMPACT_THRESHOLDS:
                            session.auto_compact = shared["auto_compact"]
                        if isinstance(shared.get("checkpoint"), dict):
                            session.checkpoint = shared["checkpoint"]
                    if session.checkpoint.get("outcome") == "in_progress":
                        session.checkpoint.update(at=time(), outcome="interrupted")
                    active = _ActiveSession(session, deque(maxlen=self._ring_size), reload_notice=True,
                                            history_pending=bool(self._history and session.claude_session_id))
                    active.shared_transcript = shared_path
                    active.compacted_at = shared.get("compacted_at")
                    active.finished.set()
                    await asyncio.to_thread(mark_origin, session.provider, session.claude_session_id)
                    self._sessions[session.id] = active

    async def _restore_history(self, active: _ActiveSession) -> None:
        if not active.history_pending:
            return
        async with active.restore_lock:
            if not active.history_pending or active.closed:
                return
            try:
                rows = await asyncio.to_thread(self._history, active.session.claude_session_id)
            except OSError:
                active.emit({"type": "notice", "level": "info", "text": "Could not read the saved conversation."}, touch=False)
            else:
                if active.closed:
                    return
                for event in history_events(rows, active.mapping):
                    active.emit(event, touch=False)
            active.history_pending = False

    async def _environment(self, provider: str) -> dict[str, str]:
        """The environment of a Claude Code process on one provider."""
        env = {key: value for key, value in os.environ.copy().items()
               if not key.upper().startswith(("ANTHROPIC", "CLAUDE_CODE_"))}
        # "uv run" puts the bridge's venv first on PATH. A hook's "python" would then be the venv launcher,
        # which opens a console window when the hook starts it detached.
        env.pop("VIRTUAL_ENV", None)
        own = os.path.normcase(os.path.join(sys.prefix, "Scripts" if os.name == "nt" else "bin"))
        if "PATH" in env and sys.prefix != sys.base_prefix:
            env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if os.path.normcase(p) != own)
        if provider == "codex":
            tiers = await asyncio.to_thread(load_tiers)
            env.update(
                ANTHROPIC_BASE_URL=f"http://127.0.0.1:{env.get('BRIDGE_PORT') or '29654'}",
                ANTHROPIC_AUTH_TOKEN="local",
                CLAUDE_CODE_ATTRIBUTION_HEADER="0",
                CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS="1",
                CLAUDE_CODE_DISABLE_1M_CONTEXT="1",
            )
            for tier in ("opus", "sonnet", "haiku", "fable"):
                if tier in tiers:
                    env[f"ANTHROPIC_DEFAULT_{tier.upper()}_MODEL"] = tiers[tier]
            # Like cli.bat: without it Claude Code assumes a 200k window and compacts at the wrong size.
            window = os.environ.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS") or await asyncio.to_thread(codex_window, tiers)
            if window:
                env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] = str(window)
        elif provider in _ROUTERS or provider in _API:
            # API key providers ride the same switch script as the routers.
            for name, value in (await _router_variables(provider)).items():
                if os.name == "nt":
                    name = name.upper()
                if value is None:
                    env.pop(name, None)
                else:
                    env[name] = value
        return env

    async def _start(self, active: _ActiveSession) -> None:
        await self._restore_history(active)
        settings = active.session
        settings.project = await asyncio.to_thread(project_context, settings.cwd)
        env = await self._environment(settings.provider)
        for name, value in RUNTIME_DEFAULTS.items():
            env.setdefault(name, value)
        env["BRIDGE_PROJECT_HAS_GIT"] = "1" if settings.project.get("git_root") else "0"
        env.pop("CLAUDE_CODE_BRIDGE_NATIVE", None)
        env["AGENT_HOST"] = "Bridge"  # as cli.bat: the person's hooks log it as the host
        env["CLAUDE_CODE_ENABLE_TODO_TOOLS"] = "1"  # as cli.bat: Claude Code offers its task tools to a few models only
        argv = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--include-partial-messages", "--replay-user-messages", "--model", settings.model, "--effort", settings.effort,
                "--permission-mode", settings.permission_mode, "--permission-prompt-tool", "stdio",
                "--append-system-prompt", session_prompt(settings.cwd, settings.project, settings.provider)]
        if settings.claude_session_id:
            argv.extend(("--resume", settings.claude_session_id))
            if active.fork:
                argv.append("--fork-session")  # a copy of the conversation under a new id, the original stays as it is
                active.fork = False
            if active.resume_at:
                argv.extend(("--resume-session-at", active.resume_at))
                active.resume_at = None
        try:
            mcp_args = await asyncio.to_thread(claude_args, settings.provider)
        except Exception:  # a session starts without the servers rather than not at all
            mcp_args = []
        argv.extend(mcp_args)
        if _GUARD_MOD.is_dir():
            argv.append(f"--plugin-dir={_GUARD_MOD}")
        process = await self._launcher(argv, env, settings.cwd)
        active.process = process
        active.reload_notice = False
        active.mapping = MapState(tasks=active.mapping.tasks)
        active.refreshing_context = False
        active.compacting = False
        active.context_due = False
        active.loop_interrupt = False
        active.reader = asyncio.create_task(self._read(active, process))
        active.status("idle", force=True)

    async def _save(self, active: _ActiveSession) -> None:
        async with active.persistence:
            await self._store.save_session(asdict(active.session))
            if active.shared_transcript is not None:
                try:
                    await asyncio.to_thread(mirror_conversation_state, active.shared_transcript,
                                            dict(active.session.checkpoint), active.session.auto_compact, active.compacted_at)
                except OSError:
                    pass  # A local transcript may be unavailable; preserve the web session index.


    async def create(self, cwd, provider, model, effort, permission_mode, resume: str | None = None,
                     history: list[dict] | None = None, fork: bool = False) -> Session:
        if provider not in PROVIDERS:
            raise ValueError("Unknown provider")
        cwd = str(Path(cwd).resolve())
        now = time()
        session = Session(uuid4().hex, Path(cwd).name or cwd, cwd, provider, model, effort,
                          permission_mode, "idle", now, now, 0.0, resume)
        transcript = None
        shared = {}
        if resume and not fork:
            transcript = await asyncio.to_thread(conversation_path, resume)
            if transcript is not None:
                shared = await asyncio.to_thread(conversation_state, transcript)
                if shared.get("auto_compact") in COMPACT_THRESHOLDS:
                    session.auto_compact = shared["auto_compact"]
                if isinstance(shared.get("checkpoint"), dict):
                    session.checkpoint = shared["checkpoint"]
                    if session.checkpoint.get("outcome") == "in_progress":
                        session.checkpoint.update(at=time(), outcome="interrupted")
        active = _ActiveSession(session, deque(maxlen=self._ring_size), fork=fork and resume is not None,
                                shared_transcript=transcript, compacted_at=shared.get("compacted_at"))
        async with self._lifecycle:
            if self._shutting_down:
                raise ValueError("Session manager is shutting down")
            try:
                past = history_events(history or [], active.mapping)
                await self._start(active)
                for event in past:
                    active.emit(event)
                await self._save(active)
            except BaseException:
                await self._terminate(active)
                raise
            self._sessions[session.id] = active
        return session

    def list(self) -> list[Session]:
        return [active.session for active in self._sessions.values()]

    def asking(self, session_id: str) -> bool:
        """Whether a session waits on a question to the user, not on a permission."""
        active = self._sessions.get(session_id)
        return active is not None and any(event.get("name") == "AskUserQuestion" for event in active.permissions.values())

    def pending_permissions(self, session_id: str) -> list[dict]:
        active = self._sessions.get(session_id)
        return [dict(request) for request in active.permissions.values()] if active else []

    def background_tasks(self, session_id: str) -> int:
        return self._sessions[session_id].mapping.background_tasks

    def get(self, session_id: str) -> Session | None:
        active = self._sessions.get(session_id)
        return active.session if active is not None else None

    async def _route(self, session: Session, text: str) -> str:
        """The tier that fits a prompt, asked of the Light tier on the session's provider. Standard when unclear."""
        try:
            env = await self._environment(session.provider)
            argv = ["claude", "-p", "--model", "haiku", "--effort", "low", "--output-format", "text",
                    "--no-session-persistence", "--tools", "", "--settings", '{"disableAllHooks":true}']
            process = await self._launcher(argv, env, session.cwd)
            try:
                async with asyncio.timeout(20):
                    stdout, _ = await process.communicate((_ROUTER_PROMPT + "\n\nRequest:\n" + text[:4000]).encode("utf-8"))
            finally:
                _kill(process)
            word = re.search(r"\b(haiku|sonnet|opus)\b", stdout.decode("utf-8", "replace"), re.IGNORECASE)
            return word.group(1).lower() if word else "sonnet"
        except (OSError, ValueError, TimeoutError):
            return "sonnet"

    async def probe(self, provider: str, model: str) -> tuple[bool, str]:
        """Ask a model for one word through Claude Code on a provider, to see that the route works. Costs a few tokens."""
        try:
            env = await self._environment(provider)
            argv = ["claude", "-p", "--model", model, "--effort", "low", "--output-format", "text",
                    "--no-session-persistence", "--tools", "", "--settings", '{"disableAllHooks":true}']
            process = await self._launcher(argv, env, str(Path.home()))
            try:
                async with asyncio.timeout(45):
                    stdout, stderr = await process.communicate(b"Reply with the single word OK.")
            finally:
                _kill(process)
        except TimeoutError:
            return False, "No answer within 45 seconds."
        except (OSError, ValueError):
            return False, "Claude Code could not start."
        text = (stdout or stderr).decode("utf-8", "replace").strip()
        if process.returncode == 0 and text:
            return True, "Answered."
        return False, (text.splitlines() or ["Failed."])[-1][:200]

    def notify(self, session_id: str, text: str) -> None:
        """Show a notice at the top of a session."""
        self._sessions[session_id].emit({"type": "notice", "level": "info", "text": text})

    async def send(self, session_id: str, text: str, attachments: list[dict] | None = None) -> None:
        """attachments: [{"name": ..., "block": <Anthropic content block>}]."""
        active = self._sessions[session_id]
        if active.session.state not in ("idle", "stopped", "error"):
            raise ValueError("Session is not idle")
        if active.refreshing_context:
            async with active.operations:
                if active.refreshing_context:
                    active.queue.append({"id": str(uuid4()), "text": text, "attachments": attachments or []})
                    active.waiting()
                    return
        if active.session.auto:
            tier = await self._route(active.session, text)
            if tier != active.session.model:
                await self.update(session_id, model=tier)
        async with active.operations:
            if active.closed or self._shutting_down:
                raise KeyError(session_id)
            if active.process is None and active.session.state in ("stopped", "error"):
                await self._restart(active)
            if active.session.state != "idle":
                raise ValueError("Session is not idle")
            active.mapping.turn_started_at = time()
            active.turn_metrics = {}
            active.loop_interrupt = False
            begin_checkpoint(active.session.checkpoint, time())
            estimate = predicted_percent(active.session.checkpoint.get("context", {}), text)
            if active.session.auto_compact and estimate >= active.session.auto_compact:
                active.emit({"type": "notice", "level": "info", "text": f"Estimated context after this prompt: {estimate}%; attachments and tool output are not included."})
            active.metadata()
            await self._save(active)
            active.status("requesting")
            active.shown(text, attachments)
            await active.write(user_line(text, [item["block"] for item in attachments or ()]))

    async def add(self, session_id: str, text: str, attachments: list[dict] | None, queue: bool) -> None:
        """A message typed in the composer. While a turn runs it goes into that turn, where Claude reads it between
        tool calls, or with `queue` waits for the turn to end. Otherwise it is sent as usual."""
        active = self._sessions[session_id]
        if active.session.state in ("idle", "stopped", "error"):
            await self.send(session_id, text, attachments)
            return
        async with active.operations:
            if active.closed or self._shutting_down:
                raise KeyError(session_id)
            item = {"id": str(uuid4()), "text": text, "attachments": attachments or []}
            # A slash command inside a turn is never reported back as read, so it waits like a queued message.
            if queue or text.startswith("/"):
                active.queue.append(item)
                active.waiting()
            else:
                active.steering[item["id"]] = item  # before the write: a turn that ends meanwhile must see it
                active.waiting()
                await active.write({**user_line(text, [a["block"] for a in item["attachments"]]), "uuid": item["id"]})
        if active.session.state == "idle" and not active.refreshing_context:
            self._drain(active)  # the turn ended while this one was on its way

    def unqueue(self, session_id: str, item_id: str) -> None:
        active = self._sessions[session_id]
        active.queue[:] = [item for item in active.queue if item["id"] != item_id]
        active.waiting()

    def _drain(self, active: _ActiveSession) -> None:
        """Sends the next queued message. A task, not an await: the reader calls this and a send may wait for it."""
        if not active.queue or active.steering or (active.draining and not active.draining.done()):
            return

        async def send_next() -> None:
            if active.closed or active.session.state != "idle" or not active.queue:
                return
            item = active.queue.pop(0)
            active.waiting()
            try:
                await self.send(active.session.id, item["text"], item["attachments"])
            except (KeyError, ValueError, OSError):
                active.queue.insert(0, item)
                active.waiting()

        active.draining = asyncio.create_task(send_next())

    async def retry(self, session_id: str, message_id: str) -> None:
        """Rewind to before a request and send it again, as the retry button of Claude Code does."""
        active = self._sessions[session_id]
        await self._restore_history(active)
        async with active.operations:
            if active.closed or self._shutting_down:
                raise KeyError(session_id)
            if active.session.state not in ("idle", "stopped", "error"):
                raise ValueError("Session is not idle")
            asked = [event for event in chain(active.history, active.ring)
                     if event["type"] == "message" and event["role"] == "user"]
            index = next((i for i, event in enumerate(asked) if event["message_id"] == message_id), None)
            if index is None:
                raise ValueError("That request is no longer in the conversation.")
            shown = asked[index]["blocks"][0]["text"]
            content = [{"type": "text", "text": shown}]
            session = active.session
            # A slash command is saved as markup, and a first request that never got an id was never saved:
            # both are only sent again.
            if not shown.startswith("/") and session.claude_session_id:
                rows = await asyncio.to_thread(self._history, session.claude_session_id) if self._history else []
                nth = sum(typed_text(event["blocks"][0]["text"]) == typed_text(shown) for event in asked[index:])
                content, resume_at, start = rewind_point(rows, shown, nth)
                await self._terminate(active)
                active.status("stopped")
                if resume_at is None:
                    session.claude_session_id = None  # nothing comes before it: a new conversation
                active.resume_at = resume_at
                self._rewind(active, asked[index], rows[:start])
                await self._restart(active)
                await self._save(active)
            elif active.process is None:
                await self._restart(active)
            active.mapping.turn_started_at = time()
            active.turn_metrics = {}
            active.loop_interrupt = False
            begin_checkpoint(active.session.checkpoint, time())
            active.metadata()
            await self._save(active)
            active.status("requesting")
            active.shown(shown, None)
            await active.write({"type": "user", "message": {"role": "user", "content": content}})

    def _rewind(self, active: _ActiveSession, request: dict, before: list[dict]) -> None:
        """Forget what was shown from a request on, and tell the browser."""
        def kept(event: dict) -> bool:
            return event["seq"] < request["seq"] or event["type"] not in _REPLAY_EVENTS

        active.history[:] = filter(kept, active.history)
        remaining = [event for event in active.ring if kept(event)]
        active.ring.clear()
        active.ring.extend(remaining)
        # The task list goes back too: rebuild it from the rows before the request.
        active.mapping = MapState()
        history_events(before, active.mapping)
        active.emit({"type": "rewind", "message_id": request["message_id"]})
        active.emit({"type": "todos", "items": [task.copy() for task in active.mapping.tasks.values()]})

    async def stop(self, session_id: str) -> None:
        active = self._sessions[session_id]
        async with active.operations:
            # Stop means stop: nothing that was waiting is sent. The browser puts the text back in the composer.
            steered = bool(active.steering)
            if active.queue or steered:
                active.queue.clear()
                active.steering.clear()
                active.waiting()
            if active.process is None or active.finished.is_set():
                return
            active.session.checkpoint.update(at=time(), outcome="interrupted")
            active.metadata()
            await self._save(active)
            if steered:  # Claude Code holds those and would run them after an interrupt
                await self._terminate(active)
                active.status("stopped")
                await self._restart(active)
                return
            interrupt = {"type": "control_request", "request_id": uuid4().hex,
                         "request": {"subtype": "interrupt"}}
            try:
                async with asyncio.timeout(5):
                    try:
                        await active.write(interrupt)
                    except ConnectionError:
                        pass  # The reader owns the exit status.
                    await active.finished.wait()
            except TimeoutError:
                if active.finished.is_set():
                    return
                await self._terminate(active)
                active.status("stopped")
                await self._restart(active)

    async def answer(self, session_id: str, request_id: str, behavior: str, message: str | None = None,
                     apply_suggestion: bool = False) -> None:
        active = self._sessions[session_id]
        async with active.operations:
            request = active.permissions[request_id]
            if behavior == "allow":
                line = control_allow(request_id, request["input"])
                suggestions = request["suggestions"]
                if apply_suggestion and suggestions:
                    line["response"]["response"]["updatedPermissions"] = [suggestions[0]]
            elif behavior == "deny":
                line = control_deny(request_id, message or "Denied by the user")
            else:
                raise ValueError("Unknown permission behavior")
            await active.write(line)
            active.permissions.pop(request_id, None)
            active.emit({"type": "permission_resolved", "request_id": request_id, "behavior": behavior})
            if active.session.state == "waiting_permission" and not active.permissions:
                active.status("streaming")

    async def update(self, session_id: str, **fields) -> Session:
        if fields.keys() - (_PROCESS_FIELDS | {"title", "auto", "auto_compact"}):
            raise ValueError("Unknown session field")
        active = self._sessions[session_id]
        async with active.operations:
            if active.closed:
                raise KeyError(session_id)
            session = active.session
            restart = active.process is not None and any(
                getattr(session, name) != fields[name] for name in fields.keys() & _PROCESS_FIELDS
            )
            if restart and not active.finished.is_set():
                raise ValueError("Session is busy")
            if restart:
                await self._terminate(active)
                active.status("stopped")
            async with active.persistence:
                updated = replace(session, **fields)
                if restart:
                    updated.state = "idle"
                await self._store.save_session(asdict(updated))
                for name, value in fields.items():
                    setattr(session, name, value)
            active.metadata()
            if restart:
                try:
                    await self._restart(active)
                except Exception:
                    await self._save(active)
                    raise
            return session

    async def _restart(self, active: _ActiveSession) -> None:
        try:
            await self._start(active)
        except Exception:
            active.status("error")
            raise

    async def _terminate(self, active: _ActiveSession) -> None:
        process, reader = active.process, active.reader
        active.process = None
        active.reader = None
        active.permissions.clear()
        active.edit_candidates.clear()
        active.drop_steering()
        if active.mapping.background_tasks:
            active.mapping.background_tasks = 0
            active.emit({"type": "background", "count": 0})
        if process is not None:
            _kill(process)
            if reader is not None:
                await asyncio.shield(reader)

    async def close(self, session_id: str) -> None:
        await self._close(self._sessions[session_id], remove=True)

    async def _close(self, active: _ActiveSession, *, remove: bool) -> None:
        async with active.operations:
            if active.closed:
                return
            await self._terminate(active)
            active.status("stopped")
            if remove:
                async with active.persistence:
                    await self._store.remove_session(active.session.id)
            active.closed = True
            del self._sessions[active.session.id]
            for subscriber in active.subscribers:
                subscriber.put_nowait(None)
            if not remove:
                await self._save(active)

    def subscribe(self, session_id: str, last_seq: int | None) -> AsyncIterator[dict]:
        active = self._sessions[session_id]

        async def events() -> AsyncIterator[dict]:
            await self._restore_history(active)
            queue: asyncio.Queue[dict | None] = asyncio.Queue()
            cursor = 0 if last_seq is None else last_seq
            notice = None
            # No await between the replay snapshot and subscribing to new events.
            if not active.closed and active.reload_notice:
                if cursor > active.seq:
                    cursor = 0  # The previous server's cursor can outlive its ring.
                active.reload_notice = False
                active.seq += 1
                notice = {"type": "notice", "level": "info", "session_id": active.session.id, "seq": active.seq,
                          "text": "Resumed session."}
            replay = [event for event in chain(active.history, active.ring) if event["seq"] > cursor]
            if not active.closed:
                active.subscribers.add(queue)
            else:
                queue.put_nowait(None)
            try:
                for event in replay:
                    yield event
                if notice is not None:
                    yield notice
                while (event := await queue.get()) is not None:
                    if event["seq"] > cursor:
                        yield event
            finally:
                active.subscribers.discard(queue)

        return events()

    async def shutdown(self) -> None:
        async with self._lifecycle:
            self._shutting_down = True
            await asyncio.gather(*(self._close(active, remove=False) for active in self._sessions.values()))

    async def _read(self, active: _ActiveSession, process: asyncio.subprocess.Process) -> None:
        stdout = process.stdout
        try:
            if stdout is not None:
                while True:
                    try:
                        line = await stdout.readline()
                    except ValueError:
                        continue  # StreamReader has discarded the oversized line or prefix.
                    if not line:
                        break
                    if active.process is not process:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(obj, dict):
                        await self._receive(active, obj)
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            _kill(process)
            # Keep draining stdout so process.wait can finish even if its pipe was full.
            if stdout is not None:
                while await stdout.read(65536):
                    pass
        code = await process.wait()
        if active.process is process:
            active.process = None
            active.reader = None
            # A failed context/compact command must not trap the next user prompt in the queue.
            active.refreshing_context = False
            active.compacting = False
            active.context_due = False
            active.permissions.clear()
            if active.mapping.background_tasks:
                active.mapping.background_tasks = 0
                active.emit({"type": "background", "count": 0})
            active.drop_steering()
            _LOG.info("session %s exit %s", active.session.id, code)
            active.status("error")
            active.emit({"type": "error", "code": code})
            active.metadata()
            await self._save(active)

    async def _record(self, active: _ActiveSession, obj: dict) -> None:
        """Records who gave a main-conversation answer, for router and API-provider sessions."""
        session = active.session
        name = _ORIGIN_NAMES.get(session.provider)
        uuid, message = obj.get("uuid"), obj.get("message") or {}
        if (not name or not session.claude_session_id or obj.get("parent_tool_use_id") or obj.get("error")
                or obj.get("isApiErrorMessage") or message.get("model") == "<synthetic>"
                or not isinstance(uuid, str) or not re.fullmatch(r"[\w-]+", uuid)):
            return
        known_id, folder = active.records
        folder = await asyncio.to_thread(record_answer, folder if known_id == session.claude_session_id else None,
                                         session.claude_session_id, name, uuid, active.model_id or session.model)
        active.records = (session.claude_session_id, folder)

    async def _receive(self, active: _ActiveSession, obj: dict) -> None:
        kind, subtype = obj.get("type"), obj.get("subtype")
        if kind == "system" and subtype == "background_tasks_changed":
            for event in map_line(obj, active.mapping):
                active.emit(event)
            return
        if kind == "system" and subtype == "compact_boundary":
            active.compacted_at = time()
        if active.refreshing_context and not (kind == "system" and subtype == "init"):
            if kind == "assistant":
                text = "\n".join(block["text"] for block in obj["message"]["content"]
                                 if block.get("type") == "text")
                context = parse_context(text)
                if context is not None:
                    active.session.checkpoint["context"] = context_summary(context)
                    active.metadata()
                    await self._save(active)
                    threshold = active.session.auto_compact
                    active.context_due = compact_due(threshold, context["percent"], time(), active.compacted_at, busy=active.compacting)
                    active.emit({"type": "context", **context, "compacted_at": active.compacted_at})
            elif kind == "result":
                total = float(obj.get("total_cost_usd") or 0)
                active.mapping.last_total_cost = max(active.mapping.last_total_cost, total)
                if active.context_due and not active.compacting and not active.mapping.background_tasks:
                    active.context_due = False
                    active.compacting = True
                    active.emit({"type": "notice", "level": "info", "text": "Context threshold reached; compacting before the next task."})
                    await active.write(user_line("/compact"))
                    return
                if active.compacting:
                    active.compacting = False
                    active.context_due = False
                active.refreshing_context = False
                self._drain(active)
            return

        if kind == "user" and obj.get("isReplay"):
            item = active.steering.pop(obj.get("uuid"), None)
            if item is not None:
                active.waiting()
                active.shown(item["text"], item["attachments"], **({} if active.followup else {"steered": True}))
                active.followup = False
            return
        if kind == "assistant":
            await self._record(active, obj)
        active.mapping.now = time()
        task_notification = (obj.get("origin") or {}).get("kind") == "task-notification"
        if kind == "user" and task_notification and active.session.state == "idle":
            active.mapping.turn_started_at = active.mapping.now
            active.status("streaming")
        for event in map_line(obj, active.mapping):
            event_type = event["type"]
            if checkpoint_event(active.session.checkpoint, active.edit_candidates, active.session.cwd, event, active.mapping.now):
                active.metadata()
                await self._save(active)
            if event_type == "session":
                session = active.session
                session.claude_session_id = event["claude_session_id"]
                active.shared_transcript = await asyncio.to_thread(conversation_path, session.claude_session_id)
                # The selected project is fixed for this session; do not overwrite it from a tool or transcript.
                session.project = await asyncio.to_thread(project_context, session.cwd)
                active.model_id = event["model"] or ""  # session.model stays the tier the menu knows
                active.metadata()
                await self._save(active)
                continue
            if event_type == "status":
                if kind == "result" and active.steering:  # the next turn starts at once, with those messages
                    active.followup = True
                    active.mapping.turn_started_at = active.mapping.now
                    active.status("requesting", force=True)
                    continue
                active.permissions.clear()
                active.status(event["state"], force=True)
                continue
            if event_type == "permission_request":
                active.permissions[event["request_id"]] = event
                active.emit(event)  # before the status, so a client that sees the state finds the request
                active.status("waiting_permission")
                continue
            elif event_type == "tool_result":
                metric = active.turn_metrics
                if event.get("is_error"):
                    category = active.session.checkpoint["last_error_class"]
                    key = "errors_" + category
                    metric[key] = metric.get(key, 0) + 1
                    metric["tool_errors"] = metric.get("tool_errors", 0) + 1
                    content = str(event.get("content", ""))
                    if "ClaudeBridge loop circuit open" in content and not active.loop_interrupt:
                        active.loop_interrupt = True
                        metric["loop_stops"] = metric.get("loop_stops", 0) + 1
                        active.emit({"type": "notice", "level": "info", "text": "Tool loop stopped. Send a new instruction to continue."})
                        asyncio.create_task(self.stop(active.session.id))
                    elif "already ran 3 times" in content:
                        metric["duplicate_blocks"] = metric.get("duplicate_blocks", 0) + 1
            elif event_type == "usage":
                active.session.cost_usd = round(active.session.cost_usd + event["last_cost_usd"], 12)
                event["cost_usd"] = active.session.cost_usd
                event["provider"] = active.session.provider
                event["model"] = event["model"] or active.session.model
                metrics = active.session.metrics
                if obj.get("is_error"):
                    category = failure_class(obj.get("errors") or obj.get("result") or "")
                    active.session.checkpoint["last_error_class"] = category
                    key = "turn_errors_" + category
                    active.turn_metrics[key] = active.turn_metrics.get(key, 0) + 1
                counts = {**active.turn_metrics, "turns": 1, "input_tokens": event["input_tokens"],
                          "output_tokens": event["output_tokens"], "cached_tokens": event.get("cached_tokens", 0),
                          "duration_s": event["duration_s"],
                          "failed_turns": int(bool(obj.get("is_error")))}
                for key, value in counts.items():
                    metrics[key] = metrics.get(key, 0) + value
                active.turn_metrics = {}  # a steered or background follow-up has its own counts
                _LOG.info("turn_metrics %s", json.dumps({"session_id": active.session.id,
                    "provider": active.session.provider, "model": event["model"], **counts},
                    ensure_ascii=True))
                active.session.checkpoint["task_counts"] = task_counts(active.mapping.tasks.values())
                finish_checkpoint(active.session.checkpoint, time(),
                                  "interrupted" if active.loop_interrupt or active.session.checkpoint.get("outcome") == "interrupted"
                                  else "error" if obj.get("is_error") else "finished",
                                  active.session.claude_session_id)
                active.metadata()
                await self._save(active)
            elif event_type in ("text_delta", "thinking_delta", "message", "tool_use"):
                if active.session.state == "requesting":
                    active.status("streaming")
                if event_type == "tool_use":
                    event["started_at"] = active.mapping.now
                    active.turn_metrics["tool_calls"] = active.turn_metrics.get("tool_calls", 0) + 1
            active.emit(event)
        if kind == "result":
            asyncio.create_task(asyncio.to_thread(mark_origin, active.session.provider, active.session.claude_session_id))
            if active.steering or active.loop_interrupt:
                return
            if active.mapping.background_tasks or task_notification:
                self._drain(active)
                return
            active.refreshing_context = True
            try:
                await active.write(user_line("/context"))
            except ConnectionError:
                pass  # An exit is reported once by the reader.
