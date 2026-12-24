"""Whether a running Claude Code has a conversation open. Blocking."""
from __future__ import annotations

import ctypes
import json
import os

from src.ui.conversations.conversation_files import claude_dir


def _pid_alive(pid: int) -> bool:
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # query only: never ends the process
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def is_open(session_id: str) -> bool:
    """Whether a running Claude Code has the conversation open. It keeps one record per session. Blocking."""
    for record in claude_dir("sessions").glob("*.json"):
        try:
            session = json.loads(record.read_bytes())
        except (OSError, ValueError):
            continue
        if isinstance(session, dict) and session.get("sessionId") == session_id and isinstance(session.get("pid"), int) and _pid_alive(session["pid"]):
            return True
    return False
