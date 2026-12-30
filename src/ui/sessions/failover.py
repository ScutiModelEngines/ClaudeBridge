"""The provider failover policy: one decision function for the web and the terminal. Pure.

An opt-in ordered list of approved provider/model pairs. Off unless the user turned it on. A switch is
eligible only for an exhausted transient availability or quota failure that came before any output, tool
activity or uncertain acceptance. Authentication, policy, validation and cancellation failures never
switch, and a failure where output may already have reached the client goes to recovery instead.

FreeRouter keeps its own routing: nothing here redirects a FreeRouter request, and a FreeRouter request is
never a destination. Approval is per destination, so an unapproved one is skipped rather than guessed.

No I/O: the caller reads and writes the saved list (src/ui/providers/failover_settings.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field

# The failure classes a switch may answer, and the ones it never answers.
#   before_output: the failure happened before any byte of the answer reached the client.
#   tool_activity: a tool call started, so the request is no longer safe to redo elsewhere.
#   uncertain: the backend may have accepted the request (a connection drop mid-stream, a timeout).
TRANSIENT = "transient"   # 429 with a retry-after, 503, 502, a slow overload: worth one more place
QUOTA = "quota"           # a plan or credit limit is used up before any output
AUTH = "auth"             # a key, sign-in or permission problem: another place cannot fix it
POLICY = "policy"         # refused on content or policy grounds: every place would refuse
VALIDATION = "validation"  # a bad request: the same body fails everywhere
CANCELLED = "cancelled"   # the user stopped it
UNKNOWN = "unknown"       # not enough to say; never a reason to switch

ELIGIBLE = frozenset({TRANSIENT, QUOTA})
NEVER = frozenset({AUTH, POLICY, VALIDATION, CANCELLED})

# The fields of the saved list, so the settings file and the form agree on one shape.
DESTINATION_FIELDS = ("provider", "model")


@dataclass(frozen=True)
class Destination:
    provider: str
    model: str

    @classmethod
    def of(cls, item: object) -> "Destination | None":
        """A destination from a saved row, or None when the row is not one."""
        if isinstance(item, Destination):
            return item
        if not isinstance(item, dict):
            return None
        provider, model = item.get("provider"), item.get("model")
        if not isinstance(provider, str) or not isinstance(model, str):
            return None
        if provider == "freemodels":  # FreeRouter routes itself and is never a failover destination
            return None
        if not provider.strip() or not model.strip() or len(provider) > 64 or len(model) > 200:
            return None
        return cls(provider, model)

    def key(self) -> tuple[str, str]:
        return (self.provider, self.model)


@dataclass(frozen=True)
class Attempt:
    """What the turn observed before the failure: the evidence the decision turns on."""
    provider: str
    model: str
    error_class: str
    got_output: bool = False    # any byte of the answer (text, thinking or a tool call) reached the client
    tool_activity: bool = False  # a tool started before the failure
    uncertain: bool = False     # the backend may have accepted it: a mid-stream drop, a timeout, a cancel
    cancelled: bool = False     # the user stopped it
    deadline_left: float | None = None  # seconds left of the original request deadline; None: no deadline


@dataclass
class Policy:
    """The decision: which destination to try next, or nothing with a reason.

    `next` is the first approved destination that is not the current one and has not been tried. `reason`
    is one of: disabled, ineligible, tool_activity, uncertain, cancelled, no_deadline, exhausted, none.
    """
    next: Destination | None = None
    reason: str = "none"
    tried: tuple[Destination, ...] = field(default_factory=tuple)
    routed_to_recovery: bool = False


def normalize(items: object) -> tuple[Destination, ...]:
    """The saved list as destinations, keeping order and dropping duplicates and FreeRouter. Pure."""
    seen: set[tuple[str, str]] = set()
    result: list[Destination] = []
    for item in items if isinstance(items, (list, tuple)) else ():
        destination = Destination.of(item)
        if destination is None or destination.key() in seen:
            continue
        seen.add(destination.key())
        result.append(destination)
    return tuple(result)


def error_class(status: int | None, code: str | None = None, message: str = "") -> str:
    """The class of an upstream failure, from its status and code. Never a body or a key.

    Mirrors src/errors.py: a quota code is `usage_limit_reached`, `usage_not_included` or
    `insufficient_quota`; a rate code is `rate_limit_exceeded` or `slow_down`."""
    if code in ("usage_limit_reached", "usage_not_included", "insufficient_quota"):
        return QUOTA
    if code in ("rate_limit_exceeded", "slow_down"):
        return TRANSIENT
    if status in (401, 403):
        return AUTH
    if status == 429:
        return TRANSIENT
    if status in (502, 503, 504, 529):
        return TRANSIENT
    if status in (400, 404, 413, 422):
        return VALIDATION
    return UNKNOWN


def capability_fits(from_destination: Destination, to_destination: Destination, windows: dict[str, int | None]) -> bool:
    """Whether `to` can stand in for `from`: an equivalent capability and at least as much context.

    The provider table names the context window of each provider; a destination that is a tier of the
    same provider always fits, since the tiers share the window. An unknown window on either side is
    refused, because equivalence cannot be shown."""
    if from_destination.model == to_destination.model and {from_destination.provider, to_destination.provider} == {"codex", "openai"}:
        return True
    incoming, outgoing = windows.get(to_destination.provider), windows.get(from_destination.provider)
    return isinstance(incoming, int) and isinstance(outgoing, int) and incoming >= outgoing


def decide(policy_on: bool, attempt: Attempt, approved: object, tried: object,
           windows: dict[str, int | None]) -> Policy:
    """The one decision function. `approved` is the saved order, `tried` the destinations already used."""
    order = normalize(approved)
    used = {destination.key() for destination in normalize(tried)}
    history = normalize(tried)
    if attempt.provider == "freemodels":
        return Policy(reason="ineligible", tried=history)
    if not policy_on:
        return Policy(reason="disabled", tried=history)
    if not order:
        return Policy(reason="none", tried=history)
    if attempt.cancelled:
        return Policy(reason="cancelled", tried=history)
    if attempt.got_output or attempt.tool_activity:
        # Output or a tool started: switching would redo work the user already saw, so recovery owns it.
        return Policy(reason="tool_activity" if attempt.tool_activity else "ineligible", tried=history,
                      routed_to_recovery=attempt.tool_activity)
    if attempt.uncertain:
        return Policy(reason="uncertain", tried=history, routed_to_recovery=True)
    if attempt.error_class not in ELIGIBLE:
        return Policy(reason="ineligible", tried=history)
    if attempt.deadline_left is not None and attempt.deadline_left <= 0:
        return Policy(reason="no_deadline", tried=history)
    current = Destination(attempt.provider, attempt.model)
    for destination in order:
        if destination.key() in used or destination.key() == current.key():
            continue
        if not capability_fits(current, destination, windows):
            used.add(destination.key())  # not usable here; do not reconsider it this turn
            continue
        return Policy(next=destination, reason=attempt.error_class, tried=(*history, current))
    return Policy(reason="exhausted", tried=history)
