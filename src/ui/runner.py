"""Own headless Claude Code processes and their browser event streams."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import sys
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, replace
from itertools import chain
from pathlib import Path
from time import time
from typing import TYPE_CHECKING
from uuid import uuid4

from src.mcp_servers.catalog import claude_args
from src.tiers import ROOT, load_claude_tiers, load_tiers
from src.ui.events import (MapState, control_allow, control_deny, history_events, rewind_point, typed_text, user_line)
from src.ui.insights import predicted_percent
from src.ui.project import project_context
from src.ui.session_events import SessionEventsMixin
from src.ui.session_policy import (COMPACT_THRESHOLDS, RUNTIME_DEFAULTS, begin_checkpoint,
                                   conversation_path, conversation_state, mirror_conversation_state, move_conversation, save_title,
                                   session_prompt)
from src.ui.session_support import (FREEMODELS_MODELS, PROVIDERS, Launcher, Session, _API, _API_TABLE,
                                    _REPLAY_EVENTS, _ROUTERS, _ActiveSession, _kill, _launch, _restored_context,
                                    codex_window, mark_origin, record_answer)
from src.ui.titles import TitleWriter, is_unnamed, short_title

if TYPE_CHECKING:
    from src.ui.store import Store

_LOG = logging.getLogger(__name__)
_PROCESS_FIELDS = {"provider", "model", "effort", "permission_mode", "cwd"}
# As the terminal band asks it: the Light tier says which tier fits a prompt. "auto" never picks Extreme.
_ROUTER_PROMPT = "\n".join((
    "You choose the model for a coding assistant request. Answer with one word only.",
    "haiku: a lookup, a short question, a rename or another trivial step.",
    "sonnet: ordinary coding, a normal bug fix, tests, documentation.",
    "opus: architecture, hard debugging, a large change across files, or high risk.",
))
_GUARD_MOD = ROOT / "mods" / "session-guard"
_SWITCH_PROVIDER = ROOT / "tools" / "switch-provider.ps1"


async def _router_variables(provider: str, model: str | None = None) -> dict[str, str | None]:
    if not await asyncio.to_thread(_SWITCH_PROVIDER.is_file):
        raise ValueError("Router provider script is missing.")
    args = ["-Provider", provider]
    if provider == "freemodels" and model:
        args += ["-Tier", model]
    try:
        process = await asyncio.create_subprocess_exec(
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_SWITCH_PROVIDER),
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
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

class SessionManager(SessionEventsMixin):
    def _now(self) -> float:
        return time()
    def __init__(self, store: Store, launcher: Launcher | None = None, ring_size: int = 2000, history=None,
                 write_titles: bool = False):
        self._store = store
        self._history = history  # claude_session_id -> saved transcript rows (blocking), or None
        self.close_turns: Callable[[str, list[dict]], Awaitable[None]] | None = None  # past_turns.close_turns
        self._launcher = launcher if launcher is not None else _launch
        self._ring_size = ring_size
        self._sessions: dict[str, _ActiveSession] = {}
        self._titles = TitleWriter(self._environment, self._launcher) if write_titles else None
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
                    restored = _restored_context(session.checkpoint, active.compacted_at)
                    if restored:
                        active.emit(restored, touch=False)
                    active.finished.set()
                    await asyncio.to_thread(mark_origin, session.provider, session.claude_session_id)
                    self._sessions[session.id] = active

    async def _environment(self, provider: str, model: str | None = None) -> dict[str, str]:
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
        elif provider == "claude":
            # Like claude-bridge.ps1 --plain: the model each tier alias means in Claude sessions.
            for tier, model in (await asyncio.to_thread(load_claude_tiers)).items():
                env[f"ANTHROPIC_DEFAULT_{tier.upper()}_MODEL"] = model
        elif provider in _ROUTERS or provider in _API:
            # API key providers ride the same switch script as the routers.
            for name, value in (await _router_variables(provider, model if provider == "freemodels" else None)).items():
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
        env = await self._environment(settings.provider, settings.model)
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
        active.mapping = MapState(tasks=active.mapping.tasks, todo_shown=active.mapping.todo_shown)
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
                     history: list[dict] | None = None, fork: bool = False, title: str | None = None,
                     auto_title: bool = False) -> Session:
        if provider not in PROVIDERS:
            raise ValueError("Unknown provider")
        if provider == "freemodels" and model not in FREEMODELS_MODELS:
            raise ValueError("Unknown FreeRouter tier")
        cwd = str(Path(cwd).resolve())
        now = time()
        session = Session(uuid4().hex, title or Path(cwd).name or cwd, cwd, provider, model, effort,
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
                                fork_of=resume if fork else None,
                                shared_transcript=transcript, compacted_at=shared.get("compacted_at"))
        restored = _restored_context(session.checkpoint, active.compacted_at)
        if restored:
            active.emit(restored, touch=False)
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
        if auto_title:
            active.auto_title = True
            active.title_source = next((event["blocks"][0].get("text") or "" for event in past
                                        if event["type"] == "message" and event.get("role") == "user" and event.get("blocks")), "")
            self._write_title(active)
        return session

    def _name(self, active: _ActiveSession, request: str) -> None:
        """Name a session that has no name of its own: from the request at once, then from the Light tier."""
        session = active.session
        if not active.auto_title:
            if request.lstrip().startswith("/") or not is_unnamed(session.title, session.cwd):
                return
            active.auto_title = True
            active.title_source = request
            session.title = short_title(request) or session.title
        elif not active.title_source and not request.lstrip().startswith("/"):
            active.title_source = request
        self._write_title(active)

    def _write_title(self, active: _ActiveSession) -> None:
        if self._titles is None or not active.title_source or active.naming is not None or active.title_tries >= 2:
            return
        active.title_tries += 1

        async def write() -> None:
            try:
                title = await self._titles.write(active.session.provider, active.title_source)
                if title and active.auto_title:  # still unnamed: the user may have typed a name meanwhile
                    await self.update(active.session.id, title=title)
            except (KeyError, OSError):
                pass  # closed meanwhile, or not saved: the short name stays
            finally:
                active.naming = None

        active.naming = asyncio.create_task(write())

    def list(self) -> list[Session]:
        return [active.session for active in self._sessions.values()]

    async def past_rows(self, claude_session_id: str, history=None) -> list[dict]:
        """The saved rows, each turn with its closing line."""
        rows = await asyncio.to_thread(history or self._history, claude_session_id)
        if self.close_turns is not None:
            await self.close_turns(claude_session_id, rows)
        return rows

    def freemodels_route(self, claude_session_id: str, info: dict) -> None:
        """FreeRouter picked a source and model for this Claude conversation: show it on its web session."""
        for active in self._sessions.values():
            if active.session.claude_session_id == claude_session_id and active.session.provider == "freemodels":
                source, model = info.get("source"), info.get("model")
                if not info.get("answered"):
                    active.emit({"type": "route", "source": source, "model": model}, touch=False)
                elif source and model:
                    active.answered(source, model, info.get("tokens_per_s"))  # goes out with the turn's usage event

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
            env = await self._environment(session.provider, session.model)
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
            env = await self._environment(provider, model)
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

    def _reset_tasks(self, active: _ActiveSession) -> None:
        """A new request starts its own checklist; earlier tasks stay only in Claude Code."""
        event = active.mapping.reset_tasks()
        if event is not None:
            active.emit(event)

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
        # Auto tier routing is switched off for now (no web UI choice); a saved `auto` flag does nothing.
        if False and active.session.auto and active.session.provider != "freemodels":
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
            self._reset_tasks(active)
            active.mapping.turn_started_at = time()
            active.turn_metrics = {}
            active.loop_interrupt = False
            begin_checkpoint(active.session.checkpoint, time())
            estimate = predicted_percent(active.session.checkpoint.get("context", {}), text)
            if active.session.auto_compact and estimate >= active.session.auto_compact:
                active.emit({"type": "notice", "level": "info", "text": f"Estimated context after this prompt: {estimate}%; attachments and tool output are not included."})
            self._name(active, text)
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
            try:
                await self.send(session_id, text, attachments)
                return
            except ValueError:
                pass  # another message started the turn first; join it below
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

    async def steer(self, session_id: str, item_id: str) -> None:
        """Move a queued message into the running turn."""
        active = self._sessions[session_id]
        async with active.operations:
            if active.closed or self._shutting_down:
                raise KeyError(session_id)
            item = next((entry for entry in active.queue if entry["id"] == item_id), None)
            if item is None:
                raise ValueError("That message is no longer queued.")
            if active.session.state in ("idle", "stopped", "error") or item["text"].startswith("/"):
                raise ValueError("That message cannot steer into a running turn.")
            active.queue[:] = [entry for entry in active.queue if entry["id"] != item_id]
            active.steering[item_id] = item
            active.waiting()
            await active.write({**user_line(item["text"], [a["block"] for a in item["attachments"]]), "uuid": item_id})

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

    async def _rewind_to(self, active: _ActiveSession, message_id: str) -> str:
        """Rewind the conversation to before a request and drop it and everything after from what was shown.
        Returns the text the user typed. The caller holds active.operations."""
        if active.closed or self._shutting_down:
            raise KeyError(active.session.id)
        if active.session.state not in ("idle", "stopped", "error"):
            raise ValueError("Session is not idle")
        asked = [event for event in chain(active.history, active.ring)
                 if event["type"] == "message" and event["role"] == "user"]
        index = next((i for i, event in enumerate(asked) if event["message_id"] == message_id), None)
        if index is None:
            raise ValueError("That request is no longer in the conversation.")
        shown = asked[index]["blocks"][0]["text"]
        session = active.session
        # A slash command is saved as markup, and a first request that never got an id was never saved:
        # there is nothing in the conversation to rewind.
        if not shown.startswith("/") and session.claude_session_id:
            rows = await asyncio.to_thread(self._history, session.claude_session_id) if self._history else []
            nth = sum(typed_text(event["blocks"][0]["text"]) == typed_text(shown) for event in asked[index:])
            _, resume_at, start = rewind_point(rows, shown, nth)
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
        return typed_text(shown)

    async def rewind(self, session_id: str, message_id: str) -> str:
        """Rewind to before a request; the browser puts its text back in the message box to edit and send again."""
        active = self._sessions[session_id]
        await self._restore_history(active)
        async with active.operations:
            return await self._rewind_to(active, message_id)

    async def edit(self, session_id: str, message_id: str, text: str,
                   attachments: list[dict] | None = None) -> None:
        """Rewind to before a request and send an edited copy in its place, overwriting the earlier one."""
        active = self._sessions[session_id]
        await self._restore_history(active)
        async with active.operations:
            await self._rewind_to(active, message_id)
            if active.closed or self._shutting_down:
                raise KeyError(session_id)
            if active.session.state != "idle":
                raise ValueError("Session is not idle")
            self._reset_tasks(active)
            active.mapping.turn_started_at = time()
            active.turn_metrics = {}
            active.loop_interrupt = False
            begin_checkpoint(active.session.checkpoint, time())
            active.metadata()
            await self._save(active)
            active.status("requesting")
            active.shown(text, attachments)
            await active.write(user_line(text, [item["block"] for item in attachments or ()]))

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
        tasks = [task.copy() for task in active.mapping.tasks.values()]
        active.mapping.todo_shown = bool(tasks)
        active.emit({"type": "rewind", "message_id": request["message_id"]})
        active.emit({"type": "todos", "items": tasks})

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
            if "cwd" in fields and fields["cwd"] != session.cwd:
                await asyncio.to_thread(move_conversation, session.claude_session_id, fields["cwd"])
            async with active.persistence:
                updated = replace(session, **fields)
                if restart:
                    updated.state = "idle"
                await self._store.save_session(asdict(updated))
                for name, value in fields.items():
                    setattr(session, name, value)
                if "title" in fields:
                    active.auto_title = False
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
            if active.naming is not None:
                active.naming.cancel()
            await self._terminate(active)
            active.status("stopped")
            await self._keep_title(active)
            if remove:
                async with active.persistence:
                    await self._store.remove_session(active.session.id)
            active.closed = True
            del self._sessions[active.session.id]
            for subscriber in active.subscribers:
                subscriber.put_nowait(None)
            if not remove:
                await self._save(active)

    @staticmethod
    async def _keep_title(active: _ActiveSession) -> None:
        """Write the session's name into its conversation. Only after its process ended: both write to that file."""
        session = active.session
        if active.auto_title or is_unnamed(session.title, session.cwd) or session.claude_session_id == active.fork_of:
            return
        try:
            await asyncio.to_thread(save_title, session.claude_session_id, session.title)
        except OSError:
            _LOG.warning("title_not_saved %s", session.id)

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
