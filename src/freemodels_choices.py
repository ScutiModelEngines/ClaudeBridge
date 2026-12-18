"""Public Smart selections; provider decorations do not change model identity."""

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
ALIASES = {alias: choice for choice, (_, *aliases) in NAMED.items() for alias in (choice, *aliases)}
LABELS = {**TIERS, **{choice: value[0] for choice, value in NAMED.items()}}
PUBLIC_MODELS = {f"freemodels-{choice}": choice for choice in LABELS}


def catalog_name_choice(model_id: str) -> str | None:
    """Map a catalog spelling to a picker label without asserting route identity."""
    slug = model_id.casefold().removeprefix("custom:").partition("#")[0].rsplit("/", 1)[-1].removesuffix(":free")
    return ALIASES.get(slug)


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
