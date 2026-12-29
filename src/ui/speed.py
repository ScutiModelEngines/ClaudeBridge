"""Output tokens per second of each streamed model response, for any provider."""
from __future__ import annotations

from dataclasses import dataclass, field

MIN_SPAN_S = 0.5  # a shorter stream is only good for an estimate
MIN_BURST_S = 0.1  # below this the answer arrived in whole parts
MIN_WAITED_TOKENS = 50  # with fewer, the wait for the answer says nothing about its speed
LIVE_EVERY_S = 1.0
CHARS_PER_TOKEN = 4


@dataclass
class SpeedMeter:
    model: str = ""
    asked_at: float | None = None
    first_at: float | None = None
    part_at: float | None = None  # the first streamed part: hidden thinking before it has no characters to count
    shown_at: float = 0.0
    tokens: int = 0
    input: int = 0  # cached input included
    chars: int = 0  # streamed after the first part, so within the measured time
    measured: dict[str, list[float]] = field(default_factory=dict)  # model -> [tokens, seconds]
    estimated: dict[str, list[float]] = field(default_factory=dict)
    rates: dict[str, list[float]] = field(default_factory=dict)  # model -> [slowest, fastest, responses]
    used: dict[str, dict] = field(default_factory=dict)  # model -> its input and output tokens

    def start(self, model: object, asked_at: float | None = None) -> dict | None:
        """A response begins: its model as a `speed` event without a rate."""
        self.model = model if isinstance(model, str) and model != "<synthetic>" else ""
        self.first_at = self.part_at = None
        self.tokens = self.input = self.chars = 0
        if self.asked_at is None:
            self.asked_at = asked_at
        return self._event(None) if self.model else None

    def _event(self, rate: float | None, estimated: bool = False) -> dict:
        return {"type": "speed", "model": self.model, "tokens_per_s": None if rate is None else round(rate, 1),
                **({"estimated": True} if estimated else {})}

    def begin(self, now: float) -> None:
        """A block opens; hidden thinking has no parts of its own, but its tokens count."""
        if self.first_at is None:
            self.first_at = now

    def delta(self, now: float, size: int) -> dict | None:
        """One streamed part; about once a second an estimate of the running response."""
        self.begin(now)
        if self.part_at is None:
            self.part_at = self.shown_at = now
            return None
        self.chars += size
        if not self.model or not self.chars or now - self.shown_at < LIVE_EVERY_S:
            return None
        self.shown_at = now
        return self._event(self.chars / CHARS_PER_TOKEN / (now - self.part_at), estimated=True)

    def prompt(self, usage: object) -> None:
        """The input of the running response: some providers count it at the start, others at the end."""
        if isinstance(usage, dict):
            self.input = max(self.input, sum(usage.get(key) or 0 for key in (
                "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")))

    def usage(self, usage: object) -> None:
        self.prompt(usage)
        tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
        if isinstance(tokens, int) and tokens > 0:
            self.tokens = tokens

    def stop(self, now: float) -> dict | None:
        """The finished response's rate as a `speed` event; None when nothing can be said about it."""
        asked_at, self.asked_at = self.asked_at, now
        if not self.model:
            return None
        add_tokens(self.used.setdefault(self.model, {}), {"input_tokens": self.input, "output_tokens": self.tokens})
        totals = self.estimated
        amount = 0.0
        span = now - self.first_at if self.first_at is not None else 0.0
        if self.tokens > 0 and span >= MIN_SPAN_S:
            totals, amount = self.measured, float(self.tokens)
        elif self.chars and self.part_at is not None and now - self.part_at >= MIN_BURST_S:
            amount, span = self.chars / CHARS_PER_TOKEN, now - self.part_at
        elif self.tokens >= MIN_WAITED_TOKENS and asked_at is not None and now - asked_at >= MIN_SPAN_S:
            amount, span = float(self.tokens), now - asked_at
        total = totals.setdefault(self.model, [0.0, 0.0])
        if not amount:
            return None
        total[0] += amount
        total[1] += span
        rate = amount / span
        if totals is self.measured and amount >= MIN_WAITED_TOKENS:  # a short answer's rate is noise
            low, high, count = self.rates.get(self.model, (rate, rate, 0))
            self.rates[self.model] = [min(low, rate), max(high, rate), count + 1]
        return self._event(rate, estimated=totals is self.estimated)

    def finish(self) -> list[dict]:
        """Each model of the turn with its average rate, then a clean meter for the next one."""
        speeds = []
        for model in dict.fromkeys((*self.measured, *self.estimated)):
            self.model = model
            estimated = model not in self.measured
            tokens, seconds = (self.estimated if estimated else self.measured)[model]
            event = self._event(tokens / seconds if seconds else None, estimated=estimated and seconds > 0)
            low, high, count = self.rates.get(model, (0, 0, 0))
            if count > 1:
                event.update(min=round(low, 1), max=round(high, 1))
            speeds.append({**{key: value for key, value in event.items() if key != "type"}, **self.used.get(model, {})})
        self.used.clear()
        self.rates.clear()
        self.measured.clear()
        self.estimated.clear()
        self.start("")
        self.asked_at = None
        return speeds


def add_tokens(entry: dict, usage: dict) -> None:
    """Adds the input and output tokens that `usage` has; an older FreeRouter names none."""
    for key in ("input_tokens", "output_tokens"):
        count = usage.get(key)
        if isinstance(count, int) and count > 0:
            entry[key] = entry.get(key, 0) + count


def add_answer(worked: list[dict], source: str, model: str, rate: object, usage: dict) -> None:
    """One entry per source and model, with the tokens of its answers; its rate is the average of those that had one."""
    entry = next((each for each in worked if (each["source"], each["model"]) == (source, model)), None)
    if entry is None:
        entry = {"source": source, "model": model, "tokens_per_s": None, "samples": 0}
        worked.append(entry)
    add_tokens(entry, usage)
    if isinstance(rate, (int, float)) and rate > 0:
        if entry["samples"]:  # one answer has no range
            entry["min"] = min(entry.get("min", entry["tokens_per_s"]), rate)
            entry["max"] = max(entry.get("max", entry["tokens_per_s"]), rate)
        total = (entry["tokens_per_s"] or 0) * entry["samples"] + rate
        entry["samples"] += 1
        entry["tokens_per_s"] = round(total / entry["samples"], 1)
