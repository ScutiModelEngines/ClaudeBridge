"""The PowerShell setup tools and the Python bridge read the same settings with the same rules."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import src.providers
from src.providers import api_providers
from src.tiers import load_tiers
from src.ui.providers.provider_variables import session_variables

ROOT = Path(__file__).parents[1]


def ps(script: str) -> str:
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if exe is None:
        pytest.skip("PowerShell is not installed")
    result = subprocess.run([exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                             "$WarningPreference = 'SilentlyContinue'; " + script],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_models_ps1_and_tiers_py_read_the_same_files(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    script = tools / "models.ps1"
    shutil.copy(ROOT / "tools" / "models.ps1", script)
    defaults = {"opus": "gpt-a", "sonnet": "gpt-b", "haiku": "gpt-h", "fable": "gpt-f"}
    cases = [
        (defaults, None),
        (defaults, '﻿{"opus": "gpt-c", "sonnet": "bad id", "haiku": "gpt-h2", "extra": "gpt-x"}'),
        (defaults, "{broken"),
        (json.loads((ROOT / "models.default.json").read_text(encoding="utf-8")),
         '{"opus": "gpt-override", "sonnet": "claude-x"}'),
    ]
    quoted = str(script).replace("'", "''")
    for shipped, saved in cases:
        (tmp_path / "models.default.json").write_text(json.dumps(shipped), encoding="utf-8")
        path = tmp_path / "models.json"
        if path.exists():
            path.unlink()
        if saved is not None:
            path.write_text(saved, encoding="utf-8")
        ps_map = json.loads(ps(f"$m = & '{quoted}'; $m | ConvertTo-Json -Compress"))
        assert ps_map == load_tiers(tmp_path)


def test_providers_ps1_and_py_return_the_same_rows(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    tools.mkdir()
    shutil.copy(ROOT / "tools" / "providers.ps1", tools / "providers.ps1")
    table = {
        "good": {"name": "Good", "auth": "token", "url": "https://good", "window": 10},
        "upper": {"name": "Upper", "auth": "TOKEN", "url": "https://upper"},
        "Bad_ID": {"name": "Bad id", "auth": "token"},
        "noauth": {"name": "No auth"},
        "weird": {"name": "Weird", "auth": "other"},
        "noname": {"auth": "bridge"},
        "notdict": 4,
    }
    (tmp_path / "providers.json").write_text(json.dumps(table), encoding="utf-8")
    monkeypatch.setattr(src.providers, "ROOT", tmp_path)
    quoted = str(tools / "providers.ps1").replace("'", "''")
    ps_table = json.loads(ps(f". '{quoted}'; Get-ApiProviders | ConvertTo-Json -Depth 5 -Compress"))
    assert ps_table == api_providers()


def test_routers_ps1_takes_its_defaults_from_providers_json(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("routers.ps1", "providers.ps1"):
        shutil.copy(ROOT / "tools" / name, tools / name)
    shutil.copy(ROOT / "providers.json", tmp_path / "providers.json")
    quoted = str(tools / "routers.ps1").replace("'", "''")
    output = json.loads(ps(f". '{quoted}'; @{{ names = $routerNames; defaults = $routerDefaults }} | "
                           "ConvertTo-Json -Depth 6 -Compress"))
    names, defaults = output["names"], output["defaults"]
    for provider_id, spec in api_providers().items():
        assert names[provider_id] == spec["name"]
        for field in ("url", "auth", "models_url", "window", "opus", "sonnet", "haiku", "fable"):
            assert defaults[provider_id].get(field) == spec.get(field)


def test_claude_models_ps1_and_tiers_py_read_the_same_files(tmp_path):
    from src.tiers import load_claude_tiers
    tools = tmp_path / "tools"
    tools.mkdir()
    script = tools / "claude-models.ps1"
    shutil.copy(ROOT / "tools" / "claude-models.ps1", script)
    shipped = '{"opus": "claude-a", "sonnet": "claude-b", "haiku": "claude-h", "fable": "claude-f"}'
    quoted = str(script).replace("'", "''")
    for saved in (None, '{"opus": "claude-c", "sonnet": "gpt-x", "extra": "claude-y"}', "{broken"):
        (tmp_path / "claude-models.default.json").write_text(shipped, encoding="utf-8")
        path = tmp_path / "claude-models.json"
        if path.exists():
            path.unlink()
        if saved is not None:
            path.write_text(saved, encoding="utf-8")
        ps_map = json.loads(ps(f"$m = & '{quoted}'; $m | ConvertTo-Json -Compress"))
        assert ps_map == load_claude_tiers(tmp_path)


@pytest.mark.parametrize(("name", "auth"), [("FreeModels", "bridge"), ("DeepSeek API", "token"), ("Anthropic API", "api_key")])
def test_provider_env_ps1_and_py_give_the_same_variables(name, auth):
    tiers = {"opus": "o", "sonnet": "s", "haiku": "h", "fable": "f"}
    script = str(ROOT / "tools" / "provider-env.ps1").replace("'", "''")
    given = json.loads(ps(f". '{script}'; $m = '{json.dumps(tiers)}' | ConvertFrom-Json; "
                          f"Get-ProviderVariables 'https://x' $m '{name}' '{auth}' | ConvertTo-Json -Compress"))
    assert given == session_variables("https://x", tiers, name, auth)
