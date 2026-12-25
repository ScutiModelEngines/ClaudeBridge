"""The environment of a Claude Code process on one provider."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from src.default_models import DEFAULT, load_default
from src.mcp_servers.router_settings import bridge_dir
from src.tiers import ROOT, load_claude_tiers, load_tiers
from src.ui.child_process import NO_WINDOW, kill, powershell
from src.ui.providers.provider_ids import API_PROVIDERS, MODELS
from src.ui.providers.provider_variables import provider_variables

_SWITCH_PROVIDER = ROOT / "tools" / "switch-provider.ps1"


async def _script_variables(provider: str, model: str | None = None) -> dict[str, str | None]:
    if os.name != "nt":
        return await asyncio.to_thread(provider_variables, provider)
    if not await asyncio.to_thread(_SWITCH_PROVIDER.is_file):
        raise ValueError("Router provider script is missing.")
    args = ["-Provider", provider]
    if provider == "freemodels" and model:
        args += ["-Tier", model]
    try:
        process = await asyncio.create_subprocess_exec(
            *powershell(_SWITCH_PROVIDER, *args), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
    except OSError:
        raise ValueError("Unable to run the router provider script.") from None
    output = asyncio.create_task(process.communicate())
    try:
        stdout, _ = await asyncio.wait_for(asyncio.shield(output), timeout=90)
    except (TimeoutError, asyncio.CancelledError) as error:
        kill(process)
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


async def provider_environment(provider: str, model: str | None = None) -> dict[str, str]:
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
        for tier in MODELS:
            if tier in tiers:
                env[f"ANTHROPIC_DEFAULT_{tier.upper()}_MODEL"] = tiers[tier]
        # Like cli.bat: without it Claude Code assumes a 200k window and compacts at the wrong size.
        default = await asyncio.to_thread(load_default, "codex")
        if default:
            tiers = {**tiers, DEFAULT: default}
        window = os.environ.get("CLAUDE_CODE_MAX_CONTEXT_TOKENS") or await asyncio.to_thread(codex_window, tiers)
        if window:
            env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] = str(window)
    elif provider == "claude":
        # Like claude-bridge.ps1 --plain: the model each tier alias means in Claude sessions.
        for tier, model in (await asyncio.to_thread(load_claude_tiers)).items():
            env[f"ANTHROPIC_DEFAULT_{tier.upper()}_MODEL"] = model
    elif provider == "freemodels" or provider in API_PROVIDERS:
        # API key providers ride the same switch script as FreeRouter.
        for name, value in (await _script_variables(provider, model if provider == "freemodels" else None)).items():
            if os.name == "nt":
                name = name.upper()
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
    return env
