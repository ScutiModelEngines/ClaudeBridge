"""Closing lines for saved turns that have none: rebuilt from the transcript and FreeRouter's own answer list."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime
from math import inf
from pathlib import Path
from time import time

from src.ui.conversations.conversation_files import claude_dir
from src.ui.conversations.records import origin_of, record_turn
from src.ui.conversations.saved_rows import prompt_texts
from src.ui.events import usage_tokens
from src.ui.providers.provider_ids import FREEMODELS_MODELS, ORIGINS
from src.ui.providers.provider_models import guess_provider, infer_provider
from src.ui.speed import MIN_WAITED_TOKENS, add_answer, add_tokens

MIN_TOKENS = 150  # in a shorter answer the wait for the first token hides the speed; used only when there is no longer one
MIN_SPAN_S = 0.5
SETTLED_S = 300  # a turn this old has ended, also when no request follows it


def _at(row: dict) -> float | None:
    try:
        return datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, AttributeError, ValueError):
        return None


def _starts_turn(row: dict) -> bool:
    if row.get("isCompactSummary"):
        return False
    if prompt_texts(row):
        return True
    content = row["message"].get("content")
    if isinstance(content, list) and content and isinstance(content[0], dict):
        content = content[0].get("text")
    return isinstance(content, str) and content.startswith(("<task-notification>", "<command-"))


def _turns(rows: list[dict]) -> list[list[dict]]:
    """The main conversation's user and assistant rows, one list per turn, each starting with its request."""
    turns: list[list[dict]] = []
    for row in rows:
        if row.get("type") not in ("user", "assistant") or row.get("isSidechain") or not isinstance(row.get("message"), dict):
            continue
        if row["type"] == "user" and _starts_turn(row):
            turns.append([])
        if turns:
            turns[-1].append(row)
    return turns


def _answers(turn: list[dict]) -> list[dict]:
    return [row for row in turn if row.get("type") == "assistant" and not row.get("isSidechain")
            and not row.get("isApiErrorMessage") and isinstance(row.get("message"), dict)
            and isinstance(row["message"].get("content"), list) and isinstance(row["message"].get("model"), str)
            and row["message"]["model"] != "<synthetic>"]


def _has_text(row: dict) -> bool:
    """Also true for the error text that ends a failed turn: the line goes under it, as in a running session."""
    content = row["message"].get("content")
    return row["type"] == "assistant" and isinstance(content, list) and any(
        isinstance(block, dict) and block.get("type") == "text" and str(block.get("text", "")).strip() for block in content)


def _speeds(turn: list[dict], answers: list[dict]) -> list[dict]:
    """Each model's rough speed. The saved times include the wait for the first token, so it reads a little low."""
    spans: dict[str, list] = {}  # message id -> [model, start, end, output, input]; one row per content block
    before = None
    known = {id(row) for row in answers}
    for row in turn:
        at = _at(row)
        if at is None:
            continue
        if id(row) in known:
            message = row["message"]
            span = spans.setdefault(str(message.get("id") or row.get("uuid")), [message["model"], before or at, at, 0, 0])
            usage = message.get("usage") or {}
            tokens = usage.get("output_tokens") or 0
            span[2], span[3], span[4] = at, max(span[3], tokens), max(span[4], usage_tokens(usage) - tokens)
        before = at
    speeds = []
    for model in dict.fromkeys(span[0] for span in spans.values()):
        timed = [(tokens, end - start) for name, start, end, tokens, _ in spans.values()
                 if name == model and tokens and end - start >= MIN_SPAN_S]
        timed = [each for each in timed if each[0] >= MIN_TOKENS] or timed
        tokens, seconds = sum(each[0] for each in timed), sum(each[1] for each in timed)
        speeds.append({"model": model, "tokens_per_s": round(tokens / seconds, 1) if tokens >= MIN_WAITED_TOKENS else None,
                       "estimated": True})
        for name, _, _, output, given in spans.values():
            if name == model:
                add_tokens(speeds[-1], {"input_tokens": given, "output_tokens": output})
    return speeds


def _tokens(answers: list[dict]) -> dict:
    """What the main conversation used; subagents have their own files, which are not read here."""
    used: dict[str, tuple[int, int]] = {}  # message id -> tokens, output; one row per content block repeats them
    for row in answers:
        key = str(row["message"].get("id") or row.get("uuid"))
        usage = row["message"].get("usage") or {}
        used[key] = max(used.get(key, (0, 0)), (usage_tokens(usage), usage.get("output_tokens") or 0))
    return {"tokens": sum(each[0] for each in used.values()), "tokens_output": sum(each[1] for each in used.values())}


def _provider(transcript: Path, uuid: object, model: str, origin: str | None) -> str | None:
    """Who gave an answer: its own record first, then what the conversation and the model id say."""
    folder = transcript.with_suffix("") / "ccb-providers"
    try:
        name = json.loads((folder / f"{uuid}.json").read_text(encoding="utf-8"))["provider"]
    except (OSError, ValueError, KeyError, TypeError):
        name = None
    known = ORIGINS.get(name) if isinstance(name, str) else None
    if known:
        return known
    # Codex and Claude answers have no record: in a conversation with records, one without came from those two.
    switched = guess_provider(model)[0] if any(folder.glob("*.json")) else None
    return switched or infer_provider({"model": model, "origin": origin})[0]


def add_closing_lines(session_id: str, rows: list[dict], answered: Iterable[dict] = ()) -> None:
    """Puts `ccbTurn` on the last answer of every turn without one. `answered` is FreeRouter's list of this session:
    it lives in FreeRouter's memory only, so what it adds to an ended turn is saved at once. Blocking."""
    transcript = next(claude_dir("projects").glob(f"*/{session_id}.jsonl"), None)
    if transcript is None:
        return
    origin = origin_of(transcript)
    routes = [each for each in answered if isinstance(each.get("at"), (int, float)) and each.get("source") and each.get("model")]
    turns = [turn for turn in _turns(rows) if _answers(turn)]
    for index, turn in enumerate(turns):
        answers = _answers(turn)
        last = next((row for row in reversed(turn) if _has_text(row)), None)
        start, end = _at(turn[0]), _at(answers[-1])
        if last is None or start is None or end is None:
            continue
        saved = [row["ccbTurn"] for row in turn if isinstance(row.get("ccbTurn"), dict)]
        if saved:
            if len(saved) == 1 and not saved[0].get("worked") and not saved[0].get("speeds"):
                saved[0]["speeds"] = _speeds(turn, answers)
            if len(saved) == 1 and "tokens" not in saved[0]:
                saved[0].update(_tokens(answers))
            continue
        following = _at(turns[index + 1][0]) if index + 1 < len(turns) else None
        model = answers[-1]["message"]["model"]
        provider = _provider(transcript, answers[-1].get("uuid"), model, origin)
        worked: list[dict] = []
        if provider == "freemodels":
            for each in routes:
                if start <= each["at"] < (following or inf):
                    add_answer(worked, each["source"], each["model"], each.get("tokens_per_s"), each)
        done = {"duration_s": max(0.0, round(end - start, 1)), "finished_at": end, "provider": provider or "",
                "model": model, "worked": worked, "speeds": _speeds(turn, answers),
                **_tokens(answers)}
        last["ccbTurn"] = done
        if worked and last.get("uuid") and (following or time() - end > SETTLED_S):
            record_turn(session_id, last["uuid"], done)


async def close_turns(answers_of: Callable[[str], Awaitable[list[dict]]], session_id: str, rows: list[dict]) -> None:
    """`add_closing_lines` with FreeRouter's list, asked for only when FreeRouter answered in this conversation."""
    routed = any(answer["message"]["model"] in FREEMODELS_MODELS for answer in _answers(rows))
    answered = await answers_of(session_id) if routed else []
    await asyncio.to_thread(add_closing_lines, session_id, rows, answered)
