"""Feature 17a: side-by-side model comparison, isolated and tool-free.

Two answers to one frozen prompt, or two answers the chat already holds. A live arm never touches the
open session's process or its workspace: it is one `claude -p` of its own, with no tools, no MCP servers,
no project or memory files, no hooks and no session persistence, so it can only read the prompt it was
given and write text back. Each arm streams, stops and retries on its own, and the frozen prompt is
written once at dispatch so a retry cannot drift. Existing answers make no provider call at all.

A live arm is refused for any destination whose isolation cannot be guaranteed (a framework provider
that cannot run a one-shot process), and a destination is never substituted for another.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import monotonic, time
from typing import TYPE_CHECKING
from uuid import uuid4

from src.default_models import model_argument
from src.ui.child_process import Launcher, kill
from src.ui.providers.provider_environment import provider_environment
from src.ui.providers.provider_ids import PROVIDERS, PROVIDER_LABELS
from src.ui.titles import ISOLATED

if TYPE_CHECKING:
    from src.ui.sessions.session_manager import SessionManager

# The prompt is frozen once; no arm may see a different one. Kept small, like an ordinary request.
_MAX_PROMPT = 100_000
# An arm that produces no output in this long is treated as stalled and stopped.
_ARM_DEADLINE = 300.0
_ARMS = 2
_ARM_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")

# The system prompt of a comparison arm: answer only, no tools, no plan, nothing to act on.
_ARM_PROMPT = (
    "You are answering one request in a side-by-side comparison. Answer the request directly and completely. "
    "You have no tools and run read-only: do not ask to run anything, do not describe commands you would run, "
    "and do not refer to files as if you could open them. If the request needs something you were not given, "
    "say what is missing and answer as far as you can."
)


@dataclass
class Arm:
    """One side of a comparison: a destination, what it has produced, and how it ended."""

    id: str
    provider: str
    model: str
    label: str
    state: str = "queued"  # queued | running | done | stopped | error
    text: str = ""
    thinking: str = ""
    error: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    duration_s: float | None = None
    output_tokens: int | None = None
    input_tokens: int | None = None
    cost_usd: float | None = None
    cost_known: bool = False
    stream_id: str = ""


@dataclass
class Comparison:
    """One comparison of a frozen prompt by two isolated arms."""

    id: str
    prompt: str
    source_session_id: str | None
    created_at: float
    arms: list[Arm] = field(default_factory=list)
    closed: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    arms_by_id: dict[str, Arm] = field(default_factory=dict)
    seq: int = 0
    transcript: list[dict] = field(default_factory=list)
    tasks: dict[str, asyncio.Task[None]] = field(default_factory=dict)
    subscribers: set[asyncio.Queue[dict | None]] = field(default_factory=set)


class ComparisonError(Exception):
    """A refusal the route turns into a 400 or 409 with its own text."""


class ComparisonRunner:
    """Runs and remembers the live comparisons of one bridge process."""

    def __init__(self, manager: SessionManager, launcher: Launcher | None = None) -> None:
        self._manager = manager
        self._launcher = launcher or _default_launcher
        self._comparisons: dict[str, Comparison] = {}
        self._lock = asyncio.Lock()

    # -- creating a comparison ------------------------------------------------

    async def start(self, source_session_id: str | None, prompt: str, destinations: list[dict]) -> Comparison:
        """Freeze the prompt once and dispatch one isolated arm per destination. Refuses an unisolatable one."""
        text = self._prompt(prompt)
        if len(destinations) != _ARMS:
            raise ComparisonError("A comparison needs exactly two destinations.")
        chosen = [self._destination(item) for item in destinations]
        for arm in chosen:
            if not await self.is_isolatable(arm["provider"]):
                raise ComparisonError(f"{PROVIDER_LABELS.get(arm['provider'], arm['provider'])} cannot run an isolated "
                                      "comparison arm, so it was not dispatched.")
        comparison = Comparison(id=uuid4().hex, prompt=text, source_session_id=source_session_id, created_at=time())
        for index, item in enumerate(chosen):
            arm = Arm(id=f"arm-{index + 1}", provider=item["provider"], model=item["model"], label=item["label"],
                      stream_id=uuid4().hex)
            comparison.arms.append(arm)
            comparison.arms_by_id[arm.id] = arm
        async with self._lock:
            self._comparisons[comparison.id] = comparison
        for arm in comparison.arms:
            self._spawn(comparison, arm)
        return comparison

    def _prompt(self, value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ComparisonError("Enter the prompt to compare.")
        if len(value) > _MAX_PROMPT:
            raise ComparisonError("The prompt is too long to compare.")
        return value

    def _destination(self, item: object) -> dict:
        if not isinstance(item, dict):
            raise ComparisonError("Each destination needs a provider and a model.")
        provider, model = item.get("provider"), item.get("model")
        if not isinstance(provider, str) or provider not in PROVIDERS:
            raise ComparisonError("Choose a supported provider for each arm.")
        if not isinstance(model, str) or not model.strip():
            raise ComparisonError("Choose a model for each arm.")
        return {"provider": provider, "model": model.strip(),
                "label": f"{PROVIDER_LABELS.get(provider, provider)} · {model.strip()}"}

    async def is_isolatable(self, provider: str) -> bool:
        """Whether a provider can run one tool-free process. A comparison arm is refused when it cannot."""
        return provider in PROVIDERS

    async def preview(self, prompt: str, destinations: list[dict]) -> dict:
        """What the panel shows before dispatch: the frozen prompt, the two destinations, and their isolation.

        No price is guessed: the bridge keeps no rate table, so a charge is unknown until an arm reports one."""
        text = self._prompt(prompt)
        if not isinstance(destinations, list) or len(destinations) != _ARMS:
            raise ComparisonError("A comparison needs exactly two destinations.")
        arms = []
        for item in destinations:
            chosen = self._destination(item)
            arms.append({**chosen, "isolated": await self.is_isolatable(chosen["provider"]),
                         "context": "Read-only, tool-free, from a fixed prompt.", "charge": "unknown"})
        return {"prompt": text, "arms": arms}

    # -- the two arms ---------------------------------------------------------

    def _spawn(self, comparison: Comparison, arm: Arm) -> None:
        comparison.tasks[arm.id] = asyncio.create_task(self._run(comparison, arm))

    async def _run(self, comparison: Comparison, arm: Arm) -> None:
        """One arm, from its own process to its own final event. A failure stays inside this arm."""
        arm.state, arm.error, arm.text, arm.thinking = "running", None, "", ""
        arm.output_tokens = arm.input_tokens = None
        arm.cost_usd, arm.cost_known = None, False
        arm.started_at, arm.finished_at, arm.duration_s = time(), None, None
        self._emit(comparison, arm, {"type": "arm", "state": arm.state, "started_at": arm.started_at})
        process = None
        try:
            env = {**await provider_environment(arm.provider, arm.model), **ISOLATED}
            env["CLAUDE_CODE_DISABLE_TERMINAL_TITLE"] = "1"
            env.pop("ANTHROPIC_CUSTOM_HEADERS", None)
            argv = ["claude", "-p", "--input-format", "stream-json", "--model", await asyncio.to_thread(model_argument, arm.provider, arm.model),
                    "--effort", "medium", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                    "--system-prompt", _ARM_PROMPT, "--no-session-persistence", "--tools", "", "--strict-mcp-config",
                    "--disable-slash-commands", "--settings", '{"disableAllHooks":true}']
            process = await self._launcher(argv, env, str(Path.home()))
            await self._pump(comparison, arm, process)
            if process.returncode not in (0, None) and arm.state == "running":
                self._fail(comparison, arm, "The arm ended without an answer.")
        except asyncio.CancelledError:
            self._stop(comparison, arm)
            raise
        except Exception as error:  # one arm's failure is this arm's alone; it never escapes as an unhandled task
            self._fail(comparison, arm, str(error) or "The arm could not start.")
        finally:
            if process is not None:
                kill(process)

    async def _pump(self, comparison: Comparison, arm: Arm, process: asyncio.subprocess.Process) -> None:
        """Feed the frozen prompt in, then read the arm's stream until it ends or its deadline passes."""
        if process.stdin is None or process.stdout is None:
            raise ValueError("The arm has no stream to write to.")
        process.stdin.write(json.dumps(_request_line(arm.stream_id, comparison.prompt)).encode("utf-8") + b"\n")
        await process.stdin.drain()
        close = getattr(process.stdin, "close", None)  # a stream that cannot be closed half-open ends with the process
        if close is not None:
            close()
        deadline = monotonic() + _ARM_DEADLINE
        while True:
            if arm.state in ("stopped", "error") or comparison.closed:
                return
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise ValueError("The arm took too long to answer.")
            try:
                line = await asyncio.wait_for(process.stdout.readline(), timeout=remaining)
            except TimeoutError:
                raise ValueError("The arm took too long to answer.") from None
            if not line:
                break
            self._line(comparison, arm, line)
        if arm.state == "running":
            self._done(comparison, arm)

    def _line(self, comparison: Comparison, arm: Arm, line: bytes) -> None:
        try:
            obj = json.loads(line)
        except ValueError:
            return
        if not isinstance(obj, dict):
            return
        kind = obj.get("type")
        if kind == "stream_event":
            self._stream(comparison, arm, obj.get("event") or {})
        elif kind == "assistant":
            self._assistant(comparison, arm, obj.get("message") or {})
        elif kind == "result":
            self._result(comparison, arm, obj)

    def _stream(self, comparison: Comparison, arm: Arm, event: dict) -> None:
        delta = event.get("delta") or {}
        kind = delta.get("type")
        if kind == "text_delta" and isinstance(delta.get("text"), str):
            arm.text += delta["text"]
            self._emit(comparison, arm, {"type": "text_delta", "text": delta["text"]})
        elif kind == "thinking_delta" and isinstance(delta.get("thinking"), str):
            arm.thinking += delta["thinking"]
            self._emit(comparison, arm, {"type": "thinking_delta", "text": delta["thinking"]})

    def _assistant(self, comparison: Comparison, arm: Arm, message: dict) -> None:
        """The finished text of an assistant line replaces the deltas, so a reload shows the whole answer."""
        blocks = message.get("content")
        if not isinstance(blocks, list):
            return
        text = "\n".join(block.get("text", "") for block in blocks
                         if isinstance(block, dict) and block.get("type") == "text")
        if text:
            arm.text = text
            self._emit(comparison, arm, {"type": "message", "text": text})

    def _result(self, comparison: Comparison, arm: Arm, obj: dict) -> None:
        """Each arm is its own one-shot process, so its reported total is its own: no shared baseline to subtract."""
        usage = obj.get("usage") or {}
        if isinstance(usage.get("output_tokens"), int):
            arm.output_tokens = usage["output_tokens"]
        if isinstance(usage.get("input_tokens"), int):
            arm.input_tokens = usage["input_tokens"]
        cost = obj.get("total_cost_usd")
        if isinstance(cost, (int, float)):
            arm.cost_usd = round(max(0.0, float(cost)), 6)
            arm.cost_known = True

    # -- stop, retry and the events of one arm --------------------------------

    async def stop(self, comparison_id: str, arm_id: str) -> Comparison:
        comparison, arm = self._arm(comparison_id, arm_id)
        self._stop(comparison, arm)
        task = comparison.tasks.get(arm_id)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return comparison

    def _stop(self, comparison: Comparison, arm: Arm) -> None:
        if arm.state in ("done", "stopped", "error"):
            return
        arm.state = "stopped"
        arm.finished_at = time()
        arm.duration_s = _elapsed(arm)
        self._emit(comparison, arm, {"type": "arm", "state": "stopped", "duration_s": arm.duration_s})

    async def retry(self, comparison_id: str, arm_id: str) -> Comparison:
        """Run one side again with the same frozen prompt. The other arm is not touched."""
        comparison, arm = self._arm(comparison_id, arm_id)
        if arm.state == "running":
            raise ComparisonError("That arm is still running. Stop it before retrying.")
        task = comparison.tasks.get(arm_id)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if not await self.is_isolatable(arm.provider):
            raise ComparisonError(f"{arm.label} cannot run an isolated comparison arm.")
        self._spawn(comparison, arm)
        return comparison

    def _fail(self, comparison: Comparison, arm: Arm, message: str) -> None:
        arm.state, arm.error = "error", message
        arm.finished_at = time()
        arm.duration_s = _elapsed(arm)
        self._emit(comparison, arm, {"type": "arm", "state": "error", "error": message, "duration_s": arm.duration_s})

    def _done(self, comparison: Comparison, arm: Arm) -> None:
        arm.state = "done"
        arm.finished_at = time()
        arm.duration_s = _elapsed(arm)
        self._emit(comparison, arm, {"type": "arm", "state": "done", "duration_s": arm.duration_s,
                                     "output_tokens": arm.output_tokens, "input_tokens": arm.input_tokens,
                                     "cost_usd": arm.cost_usd, "cost_known": arm.cost_known})

    def _emit(self, comparison: Comparison, arm: Arm, event: dict) -> None:
        comparison.seq += 1
        payload = {"comparison_id": comparison.id, "arm_id": arm.id, "seq": comparison.seq, **event}
        comparison.transcript.append(payload)
        for queue in comparison.subscribers:
            queue.put_nowait(payload)

    # -- reading and housekeeping ---------------------------------------------

    def get(self, comparison_id: str) -> Comparison | None:
        comparison = self._comparisons.get(comparison_id)
        return None if comparison is None or comparison.closed else comparison

    def view(self, comparison_id: str) -> dict:
        comparison = self.get(comparison_id)
        if comparison is None:
            raise KeyError(comparison_id)
        return _view(comparison)

    def subscribe(self, comparison_id: str, last_seq: int | None = None) -> asyncio.Queue[dict | None]:
        comparison = self.get(comparison_id)
        if comparison is None:
            raise KeyError(comparison_id)
        queue: asyncio.Queue[dict | None] = asyncio.Queue()
        # Everything before this cursor is already shown; a browser that reconnects asks only for the rest.
        for event in comparison.transcript:
            if last_seq is None or event["seq"] > last_seq:
                queue.put_nowait(event)
        comparison.subscribers.add(queue)
        return queue

    def unsubscribe(self, comparison_id: str, queue: asyncio.Queue[dict | None]) -> None:
        comparison = self._comparisons.get(comparison_id)
        if comparison is not None:
            comparison.subscribers.discard(queue)

    async def close(self, comparison_id: str) -> None:
        async with self._lock:
            comparison = self._comparisons.pop(comparison_id, None)
        if comparison is None:
            return
        comparison.closed = True
        for task in comparison.tasks.values():
            if not task.done():
                task.cancel()
        await asyncio.gather(*comparison.tasks.values(), return_exceptions=True)
        for queue in comparison.subscribers:
            queue.put_nowait(None)

    async def shutdown(self) -> None:
        for comparison_id in list(self._comparisons):
            await self.close(comparison_id)

    def _arm(self, comparison_id: str, arm_id: str) -> tuple[Comparison, Arm]:
        if not _ARM_ID.fullmatch(arm_id):
            raise ComparisonError("Unknown comparison arm.")
        comparison = self.get(comparison_id)
        if comparison is None:
            raise ComparisonError("That comparison is no longer open.")
        arm = comparison.arms_by_id.get(arm_id)
        if arm is None:
            raise ComparisonError("Unknown comparison arm.")
        return comparison, arm

    # -- existing answers (no provider call) -----------------------------------

    def existing(self, session_id: str, left_id: str, right_id: str) -> dict:
        """Two answers the chat already holds, side by side. Reads the session ring only: no provider call."""
        active = self._manager._sessions.get(session_id)
        answers = _answers(active)
        left, right = answers.get(left_id), answers.get(right_id)
        if left is None or right is None:
            raise ComparisonError("Those two answers are not in this chat any more.")
        return {"prompt": left["prompt"] or right["prompt"], "arms": [
            {"id": "arm-1", "label": left["model"] or "Answer A", "state": "done", "text": left["text"],
             "message_id": left_id, "duration_s": left["duration_s"], "output_tokens": left["output_tokens"]},
            {"id": "arm-2", "label": right["model"] or "Answer B", "state": "done", "text": right["text"],
             "message_id": right_id, "duration_s": right["duration_s"], "output_tokens": right["output_tokens"]},
        ]}


def _request_line(stream_id: str, prompt: str) -> dict:
    """The one line a `claude -p --input-format stream-json` process reads from stdin."""
    return {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": prompt}]},
            "parent_tool_use_id": None, "session_id": stream_id}


def _answers(active: object) -> dict[str, dict]:
    """Visible assistant answers of one open session, by message id, each with the request that asked for it."""
    if active is None:
        return {}
    messages = [event for event in (*getattr(active, "history", []), *getattr(active, "ring", [])) if isinstance(event, dict)]
    answers: dict[str, dict] = {}
    prompt = ""
    for event in messages:
        if event.get("type") != "message":
            continue
        blocks = event.get("blocks")
        text = "\n".join(block.get("text", "") for block in blocks
                         if isinstance(block, dict) and block.get("type") == "text") if isinstance(blocks, list) else ""
        if event.get("role") == "user":
            prompt = text
        elif event.get("role") == "assistant" and text.strip() and isinstance(event.get("message_id"), str):
            done = event.get("done") if isinstance(event.get("done"), dict) else {}
            provider, model = done.get("provider"), done.get("model")
            answers[event["message_id"]] = {
                "text": text, "prompt": prompt,
                "model": " · ".join(part for part in (provider, model) if isinstance(part, str) and part),
                "duration_s": done.get("duration_s"), "output_tokens": done.get("tokens_output")}
    return answers


def _elapsed(arm: Arm) -> float | None:
    if arm.started_at is None or arm.finished_at is None:
        return None
    return round(arm.finished_at - arm.started_at, 3)


def _view(comparison: Comparison) -> dict:
    return {"comparison_id": comparison.id, "prompt": comparison.prompt,
            "source_session_id": comparison.source_session_id, "created_at": comparison.created_at,
            "arms": [{key: value for key, value in asdict(arm).items() if key != "stream_id"}
                     for arm in comparison.arms]}


async def _default_launcher(argv: list[str], env: dict[str, str], cwd: str) -> asyncio.subprocess.Process:
    from src.ui.child_process import launch_claude
    return await launch_claude(argv, env, cwd)
