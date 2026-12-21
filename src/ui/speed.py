"""Output tokens per second of each streamed model response, for any provider."""
from __future__ import annotations

from dataclasses import dataclass, field

MIN_SPAN_S = 0.5  # shorter streams arrive in whole parts and give no honest rate


@dataclass
class SpeedMeter:
    model: str = ""
    first_at: float | None = None
    last_at: float | None = None
    tokens: int = 0
    totals: dict[str, list[float]] = field(default_factory=dict)  # model -> [tokens, seconds]

    def start(self, model: object) -> None:
        self.model = model if isinstance(model, str) and model != "<synthetic>" else ""
        self.first_at = self.last_at = None
        self.tokens = 0

    def delta(self, now: float) -> None:
        if self.first_at is None:
            self.first_at = now
        self.last_at = now

    def usage(self, usage: object) -> None:
        tokens = usage.get("output_tokens") if isinstance(usage, dict) else None
        if isinstance(tokens, int) and tokens > 0:
            self.tokens = tokens

    def stop(self, now: float) -> dict | None:
        """The finished response's rate as a `speed` event; None when it cannot be measured."""
        if not self.model or self.first_at is None or self.tokens <= 0:
            return None
        span = now - self.first_at
        if span < MIN_SPAN_S:
            return None
        total = self.totals.setdefault(self.model, [0.0, 0.0])
        total[0] += self.tokens
        total[1] += span
        return {"type": "speed", "model": self.model, "tokens_per_s": round(self.tokens / span, 1)}

    def finish(self) -> list[dict]:
        """Each model's average rate over the turn, then a clean meter for the next one."""
        speeds = [{"model": model, "tokens_per_s": round(tokens / seconds, 1)}
                  for model, (tokens, seconds) in self.totals.items() if seconds > 0]
        self.totals.clear()
        self.start("")
        return speeds
