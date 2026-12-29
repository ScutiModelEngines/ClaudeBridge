"""Starts an MCP server the user added (`run <name>`) or prints its headers as JSON (`headers <name>`).

Claude Code calls it by its path. `run` writes nothing to stdout: that is the protocol of the server.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[2])  # run by path: the session's folder is not this project

from src.mcp_servers.own_servers import choose_account, load, opened_account  # noqa: E402


def main(action: str, name: str) -> int:
    entry = load().get(name)
    if entry is None:
        raise ValueError(f"ClaudeBridge has no MCP server {name}.")
    secrets = opened_account(choose_account(name, entry))
    if action == "headers":
        print(json.dumps(secrets))
        return 0
    command = shutil.which(entry["command"])  # finds npx.cmd for npx
    if command is None:
        raise ValueError(f"Command not found: {entry['command']}")
    return subprocess.run([command, *entry["args"]], env={**os.environ, **secrets}).returncode


if __name__ == "__main__":
    try:
        sys.exit(main(*sys.argv[1:3]))
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
