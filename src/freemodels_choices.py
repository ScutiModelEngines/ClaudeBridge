"""Public Smart selections; provider decorations do not change model identity."""
import re

TIERS = {"light": "Light", "standard": "Standard", "heavy": "Heavy", "extreme": "Extreme"}
# Maintain current releases independently of router availability. Only exact spellings are aliases.
NAMED = {
    "deepseek-v4-1-flash-1214": ("DeepSeek Flash V4.1 1214", "deepseek-v4.1-flash-1214", "deepseek-flash-v4.1-1214", "deepseek-v4-1-flash-1214-261214"),
    "minimax-m4": ("MiniMax-M4",),
    "qwen4": ("Qwen4",),
    "qwen4-max": ("Qwen4 Max",),
    "qwen4-35b-a3b": ("Qwen4 35B A3B",),
    "gemini-4-neon": ("Gemini Neon", "gemini-neon"),
    "claude-fable-5-2": ("Claude Fable 5.2", "claude-fable-5.2"),
    "claude-opus-5-5": ("Claude Opus 5.5", "claude-opus-5.5"),
    "claude-sonnet-5-5": ("Claude Sonnet 5.5", "claude-sonnet-5.5"),
    "claude-haiku-5-5": ("Claude Haiku 5.5", "claude-haiku-5.5"),
    "gpt-6-3-astra": ("GPT-6.3 Astra", "gpt-6.3-astra"),
    "gpt-6-2-astra": ("GPT-6.2 Astra", "gpt-6.2-astra"),
    "gpt-6-2-sol": ("GPT-6.2 Sol", "gpt-6.2-sol"),
}
NAMED_TIERS = {
    "gemini-4-neon": "extreme",
    "gpt-6-3-astra": "extreme",
    "gpt-6-2-astra": "heavy",
    "gpt-6-2-sol": "standard",
}
# How each choice orders its eligible routes. Tiers spread load over routes of equal quality, so one free route is
# not driven into its rate limit while equal ones idle. Named models pick the rule that suits the model:
# fastest for small/flash models, reliable for large reasoning models, sticky where the same upstream keeps the
# prompt cache warm over a long session, spread for models whose routes each carry a small free quota.
NAMED_STRATEGIES = {
    "deepseek-v4-1-flash-1214": "fastest",
    "minimax-m4": "spread",
    "qwen4": "spread",
    "qwen4-max": "reliable",
    "qwen4-35b-a3b": "fastest",
    "gemini-4-neon": "reliable",
    "claude-fable-5-2": "sticky",
    "claude-opus-5-5": "sticky",
    "claude-sonnet-5-5": "sticky",
    "claude-haiku-5-5": "fastest",
    "gpt-6-3-astra": "reliable",
    "gpt-6-2-astra": "sticky",
    "gpt-6-2-sol": "fastest",
}
STRATEGY_TEXT = {
    "balanced": "Balanced: routes within 10% success and 1.5x first-token time of the best take turns, "
                "least recently used first; slower or less reliable routes follow as fallbacks.",
    "fastest": "Fastest: the route with the shortest median time to first token goes first.",
    "reliable": "Reliable: the route with the highest recent success rate goes first, then the faster one.",
    "sticky": "Sticky: the route that last answered goes first, so the upstream prompt cache stays warm.",
    "spread": "Spread: routes take turns, least recently used first, so no single free quota runs out.",
}


def strategy_of(choice: str) -> str:
    """The routing strategy of a tier or named-model slug; unlisted named models use reliable."""
    return "balanced" if choice in TIERS else NAMED_STRATEGIES.get(choice, "reliable")


def order_by_strategy(strategy: str, items: list, stats) -> list:
    """Order routes for one strategy. ``stats(item)`` returns
    (success_rate, first_token_ms or inf, last_used_at, last_success_at); timestamps are 0 when never."""
    def key(item):
        rate, latency, used, ok = stats(item)
        if strategy == "fastest":
            return (latency, -rate)
        if strategy == "sticky":
            return (-ok, -rate, latency)
        if strategy == "spread":
            return (used, -rate, latency)
        return (-rate, latency)

    ordered = sorted(items, key=key)
    if strategy != "balanced" or len(ordered) < 2:
        return ordered
    best_rate, best_latency = stats(ordered[0])[:2]
    limit = max(best_latency * 1.5, best_latency + 2000)
    band = [item for item in ordered if stats(item)[0] >= best_rate - 0.1 and stats(item)[1] <= limit]
    band.sort(key=lambda item: stats(item)[2])  # stable: equal use keeps the reliability order
    return band + [item for item in ordered if item not in band]


ALIASES = {alias: choice for choice, (_, *aliases) in NAMED.items() for alias in (choice, *aliases)}
LABELS = {**TIERS, **{choice: value[0] for choice, value in NAMED.items()}}
PUBLIC_MODELS = {f"freemodels-{choice}": choice for choice in LABELS}


_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
_ACRONYMS = {"gpt", "glm", "llm", "moe", "oss", "vl", "ai"}
TIER_RANK = {"extreme": 0, "heavy": 1, "standard": 2, "light": 3}
DEFAULT_PINNED = tuple(NAMED)


def public_id(choice: str) -> str:
    return f"freemodels-{choice}"


def choice_of_public(model: object) -> str | None:
    """The tier or named-model slug a public model id selects, if it is well formed."""
    if not isinstance(model, str) or not model.startswith("freemodels-"):
        return None
    choice = model[len("freemodels-"):]
    return choice if choice in TIERS or _SLUG.match(choice) else None


def catalog_name_choice(model_id: str) -> str | None:
    """Map a catalog spelling to a named-model slug without asserting route identity.

    Spellings that differ only by provider prefix, ``custom:``, ``#`` suffix, ``:free``/``-free``,
    case, dots or underscores share one slug, so they combine into one named model.
    """
    slug = model_id.casefold().removeprefix("custom:").partition("#")[0].rsplit("/", 1)[-1].removesuffix(":free")
    known = ALIASES.get(slug)
    if known:
        return known
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-").removesuffix("-free")
    known = ALIASES.get(slug)
    if known:
        return known
    if slug in TIERS or not _SLUG.match(slug) or not re.search(r"[a-z]", slug):
        return None
    return slug


def row_choice(model_id: str, catalog_name: str | None = None) -> str | None:
    """The one named model a catalog row belongs to; a maintained name wins over a derived slug."""
    found = [choice for choice in (catalog_name_choice(model_id),
                                   catalog_name_choice(catalog_name) if catalog_name else None) if choice]
    return next((choice for choice in found if choice in NAMED), found[0] if found else None)


def choice_label(choice: str) -> str:
    """Display name: the maintained label, else the slug in title case (35b -> 35B, gpt -> GPT)."""
    if choice in LABELS:
        return LABELS[choice]
    words = []
    for token in choice.split("-"):
        if token in _ACRONYMS or re.fullmatch(r"[a-z]?\d+[a-z]?", token):
            words.append(token.upper())
        else:
            words.append(token.capitalize())
    return " ".join(words)


def order_models(models: list[dict]) -> list[dict]:
    """Group (tiers, pinned, unpinned), available first, then tier extreme to light, then name."""
    return sorted(models, key=lambda model: (
        model["group"], not model["available"], TIER_RANK.get(model.get("tier"), 4), model["label"].casefold()))


def named_tier(model_id: str, catalog_name: str | None = None) -> str | None:
    """Return the maintained Smart tier for a named model, if one is assigned."""
    for value in (catalog_name, model_id):
        if value:
            choice = catalog_name_choice(value)
            if choice in NAMED_TIERS:
                return NAMED_TIERS[choice]
    return None


def matches(choice: str, router: str, model_id: str, tier: str | None,
            *, allow_flat: bool = False, catalog_name: str | None = None) -> bool:
    """Match a tier or model slug; flat FreeLLMAPI aliases need imported route evidence."""
    if choice in TIERS:
        return choice == tier
    model = model_id.casefold()
    if (router == "freellmapi" and not model.startswith("custom:") and "/" not in model
            and not allow_flat):
        # Flat catalog names are not evidence of a pinned upstream model.
        return False
    return choice in {catalog_name_choice(model_id),
                      catalog_name_choice(catalog_name) if catalog_name else None}
