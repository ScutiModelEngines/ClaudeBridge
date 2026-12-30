"""Project profiles (feature 14): the saved launch settings of one project folder.

A profile belongs to one execution host and one canonical folder. Nothing of a sibling or a parent
folder is ever borrowed: the match is exact. A profile holds a provider, a model, an effort, the Auto
preference and a subset of the MCP servers that are already enabled, which the session may use.

The file carries no secret and promises nothing: no key, no permission elevation and no provider
fallback consent. It is applied to new sessions only. An explicit choice comes before the profile,
the profile before the global defaults, and a profile value that cannot be used right now is reported
as unresolved, never quietly replaced. Editing or resetting a profile leaves running sessions alone.

Blocking file I/O; the routes call it in a thread. ``resolve`` itself is pure.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from src.bridge_folder import bridge_dir
from src.default_models import DEFAULT, offered
from src.errors import BridgeError
from src.mcp_servers import own_servers
from src.mcp_servers.catalog import fixed_ids, states
from src.provider_settings import write_json
from src.ui.providers.provider_ids import FREEMODELS_MODELS, MODELS, PROVIDERS, OpenIds
from src.ui.providers.provider_models import models_and_labels, tier_models
from src.ui.sandbox.place import is_sandbox, parse
from src.ui.session_policy import COMPACT_THRESHOLDS, DEFAULT_COMPACT

FILE = "project-profiles.json"
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The model ids a picker offers, the same set request_fields accepts.
MODEL_IDS = OpenIds((*MODELS, DEFAULT, *FREEMODELS_MODELS))

# A profile names at most this many MCP servers, each a short id from the catalog or the user's own.
MCP_LIMIT = 32
MCP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# A model id Claude Code accepts as an argument (as src/default_models.py): no spaces, quotes or leading dash.
ANY_MODEL_ID = re.compile(r"[A-Za-z0-9~@][A-Za-z0-9._:/@\[\]~+-]{0,199}")


@dataclass(frozen=True)
class Identity:
    """A project is its execution host and its canonical folder: one host is never another's."""

    host: str
    folder: str


@dataclass(frozen=True)
class Profile:
    host: str
    folder: str
    provider: str
    model: str
    effort: str
    auto: bool
    mcps: tuple[str, ...] = ()
    auto_compact: int = DEFAULT_COMPACT


@dataclass(frozen=True)
class Resolved:
    """What a new session of this project starts with, and where each value came from."""

    provider: str
    model: str
    effort: str
    auto: bool
    auto_compact: int
    mcps: tuple[str, ...]
    uses_profile: bool
    sources: dict[str, str] = field(default_factory=dict)


def identity_of(cwd: str) -> Identity:
    """The host and canonical folder a session of `cwd` runs in. Blocking for a local folder."""
    if is_sandbox(cwd):
        place = parse(cwd)
        return Identity(place.sandbox, place.path)
    return Identity("local", str(Path(cwd).resolve()))


def _key(identity: Identity) -> str:
    return f"{identity.host}\0{identity.folder}"


def _read() -> dict:
    try:
        data = json.loads((bridge_dir() / FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _clean(raw: object) -> Profile | None:
    """One saved profile, or None when it cannot be used: a value the app no longer accepts, or a wrong shape."""
    if not isinstance(raw, dict):
        return None
    host, folder = raw.get("host"), raw.get("folder")
    if not isinstance(host, str) or not host or not isinstance(folder, str) or not folder:
        return None
    provider = raw.get("provider") if raw.get("provider") in PROVIDERS else "codex"
    model = raw.get("model")
    if not isinstance(model, str) or not ANY_MODEL_ID.fullmatch(model):
        model = DEFAULT
    effort = raw.get("effort") if raw.get("effort") in EFFORTS else "medium"
    auto_compact = raw.get("auto_compact")
    if type(auto_compact) is not int or auto_compact not in COMPACT_THRESHOLDS:
        auto_compact = DEFAULT_COMPACT
    mcps = raw.get("mcps")
    names = (tuple(sorted({name for name in mcps if isinstance(name, str) and MCP_ID.fullmatch(name)}))
             if isinstance(mcps, list) else ())
    return Profile(host, folder, provider, model, effort, raw.get("auto") is True, names[:MCP_LIMIT], auto_compact)


def load() -> dict[str, Profile]:
    """Every saved profile, keyed by host and folder. A broken entry is left out, never guessed."""
    found: dict[str, Profile] = {}
    for raw in _read().values():
        profile = _clean(raw)
        if profile is not None:
            found.setdefault(_key(Identity(profile.host, profile.folder)), profile)
    return found


def find(identity: Identity) -> Profile | None:
    """The profile of exactly this host and folder. Never a parent's or a sibling's."""
    return load().get(_key(identity))


def _store(profiles: dict[str, Profile]) -> None:
    bridge_dir().mkdir(parents=True, exist_ok=True)
    write_json(FILE, {key: {"host": item.host, "folder": item.folder, "provider": item.provider,
                            "model": item.model, "effort": item.effort, "auto": item.auto,
                            "mcps": list(item.mcps), "auto_compact": item.auto_compact}
                      for key, item in profiles.items()})


def save(profile: Profile) -> None:
    """Create or replace the profile of one project. Running sessions are not touched."""
    profiles = load()
    profiles[_key(Identity(profile.host, profile.folder))] = profile
    _store(profiles)


def reset(identity: Identity) -> bool:
    """Forget the profile of one project. True when one was there; running sessions stay as they are."""
    profiles = load()
    if profiles.pop(_key(identity), None) is None:
        return False
    _store(profiles)
    return True


def fixed_names() -> tuple[str, ...]:
    """The names of every MCP server: the built-in catalog, the presets and the user's own."""
    return tuple(sorted({*fixed_ids(), *own_servers.load()}))


def enabled_names() -> tuple[str, ...]:
    """The MCP servers switched on now, the set a profile may draw its subset from."""
    return tuple(sorted(row["id"] for row in states() if row.get("enabled")))


def _canonical_folder(folder: str) -> str:
    if is_sandbox(folder):
        try:
            return parse(folder).uri
        except ValueError as error:
            raise BridgeError(400, str(error)) from None
    try:
        return str(Path(folder).resolve())
    except OSError:
        raise BridgeError(400, "The project folder could not be read.") from None


def _check_model(provider: str, model: object) -> str:
    """The stored model id. A tier or provider-specific id is kept as written; anything malformed is refused."""
    if not isinstance(model, str) or not model or not ANY_MODEL_ID.fullmatch(model):
        raise BridgeError(400, "That model id cannot be used.")
    return model


def check(fields: dict) -> Profile:
    """Validate a form's values into a profile. Raises BridgeError(400) on a bad field.

    A profile never carries a secret, a permission mode or a fallback choice: unknown keys are refused
    by the route, and the MCP names must be servers that exist. Whether one is enabled now is shown to
    the form, never enforced here, so a profile survives a switch being flipped.
    """
    host, folder = fields.get("host"), fields.get("folder")
    if not isinstance(host, str) or not host.strip():
        raise BridgeError(400, "host must name the project's execution host.")
    if not isinstance(folder, str) or not folder.strip():
        raise BridgeError(400, "folder must name the project folder.")
    provider = fields.get("provider")
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise BridgeError(400, "Choose a supported provider.")
    model = _check_model(provider, fields.get("model"))
    effort = fields.get("effort")
    if effort is not None and effort not in EFFORTS:
        raise BridgeError(400, "Unsupported effort.")
    auto = fields.get("auto")
    if auto is not None and not isinstance(auto, bool):
        raise BridgeError(400, "auto must be true or false.")
    auto_compact = fields.get("auto_compact")
    if auto_compact is not None and (type(auto_compact) is not int or auto_compact not in COMPACT_THRESHOLDS):
        raise BridgeError(400, "Unsupported auto-compact threshold.")
    mcps = fields.get("mcps")
    if mcps is not None:
        if (not isinstance(mcps, list) or len(mcps) > MCP_LIMIT
                or any(not isinstance(name, str) or not MCP_ID.fullmatch(name) for name in mcps)):
            raise BridgeError(400, "Invalid MCP server list.")
        known = set(fixed_names())
        unknown = next((name for name in mcps if name not in known), None)
        if unknown is not None:
            raise BridgeError(400, f"Unknown MCP server: {unknown}.")
    canonical = _canonical_folder(folder) if host == "local" else parse(f"forge://{host}{folder}").path
    return Profile(host.strip(), canonical, provider, model, effort or "medium",
                   auto is True, tuple(sorted(set(mcps or ()))), DEFAULT_COMPACT if auto_compact is None else auto_compact)


def availability(profile: Profile) -> dict:
    """What of this profile cannot be used right now, for the form to show. Blocking, no model call.

    A stale model, an MCP server the app no longer knows, and one that is switched off are named so
    that the person can fix the profile. None of them is silently replaced at launch.
    """
    models, _ = models_and_labels(profile.provider)
    model_ok = bool(models) and (profile.model in models or profile.model == DEFAULT
                                 or any(tier_models(profile.provider).get(tier) == profile.model for tier in MODELS))
    known = set(fixed_names())
    on = set(enabled_names())
    stale = [name for name in profile.mcps if name not in known]
    disabled = [name for name in profile.mcps if name in known and name not in on]
    return {
        "models": [model for model in models if model in MODEL_IDS or model == DEFAULT],
        "model_ok": model_ok,
        "model_problem": None if model_ok else "This model is no longer offered by its provider.",
        "mcp_stale": stale,
        "mcp_disabled": disabled,
        "unavailable": not model_ok or bool(stale) or bool(disabled),
    }


def _row(identity: Identity, profile: Profile | None) -> dict:
    """The form's row for one project: its saved profile, or an empty one with the identity filled in."""
    common = {"host": identity.host, "folder": identity.folder, "saved": profile is not None,
              "providers": list(PROVIDERS), "fixed_names": list(fixed_names()),
              "enabled_names": list(enabled_names())}
    if profile is None:
        return {**common, "provider": None, "model": None, "effort": None, "auto": None,
                "mcps": None, "auto_compact": None, "availability": None}
    return {**common, "provider": profile.provider, "model": profile.model, "effort": profile.effort,
            "auto": profile.auto, "mcps": list(profile.mcps), "auto_compact": profile.auto_compact,
            "availability": availability(profile)}


def read(cwd: str) -> dict:
    """The saved profile of `cwd`'s project, for the new-session form. Blocking."""
    identity = identity_of(cwd)
    return _row(identity, find(identity))


def read_identity(identity: Identity) -> dict:
    """The saved profile of a host and folder given directly (a remote project the form is editing)."""
    return _row(identity, find(identity))


def resolve(cwd: str, settings: dict, explicit: dict | None = None, profile: Profile | None = None) -> Resolved:
    """What launching a session of this project uses.

    Precedence: an explicit choice, then the profile, then the global defaults. `explicit` names only
    the qualities the caller really chose, so an absent key is not a choice. A profile value with no
    usable model of its provider is still resolved here; the launch reports it rather than switching.
    """
    explicit = explicit or {}
    profile = profile if profile is not None else find(identity_of(cwd))
    sources: dict[str, str] = {}
    provider = _pick(explicit, "provider", profile.provider if profile else None,
                     settings["default_provider"], sources)
    # The profile's own folder only counts when its provider survived; an explicit provider with no model
    # is a real choice too, so the profile's model never leaks onto another provider.
    profile_model = profile.model if profile is not None and profile.provider == provider else None
    if "provider" in explicit and "model" not in explicit:
        profile_model = None
    model = _pick(explicit, "model", profile_model, settings["default_model"], sources)
    effort = _pick(explicit, "effort", profile.effort if profile else None, settings["default_effort"], sources)
    auto = explicit["auto"] if "auto" in explicit else bool(profile.auto) if profile else False
    sources["auto"] = "explicit" if "auto" in explicit else "profile" if profile else "default"
    auto_compact = (explicit["auto_compact"] if "auto_compact" in explicit
                    else profile.auto_compact if profile else DEFAULT_COMPACT)
    return Resolved(provider, model, effort, bool(auto), int(auto_compact),
                    tuple(profile.mcps) if profile else (), profile is not None, sources)


def _pick(explicit: dict, name: str, profile_value: str | None, fallback: str, sources: dict[str, str]) -> str:
    if explicit.get(name):
        sources[name] = "explicit"
        return str(explicit[name])
    if profile_value:
        sources[name] = "profile"
        return profile_value
    sources[name] = "default"
    return fallback


def launch_model(resolved: Resolved) -> str:
    """The model id Claude Code is given: the one behind a tier or a default, the id itself otherwise."""
    return resolved.model if resolved.model in FREEMODELS_MODELS else offered(resolved.provider, resolved.model)


def mcp_for_launch(resolved: Resolved) -> list[str]:
    """The profile's MCP servers to load for this launch, without flipping any global switch.

    The subset is the profile's names intersected with the servers enabled now: a name switched off
    everywhere is reported by `availability`, never turned on by a launch.
    """
    on = set(enabled_names())
    return [name for name in resolved.mcps if name in on]
