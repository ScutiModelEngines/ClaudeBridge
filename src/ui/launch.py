"""The claudebridge:// link: the only way the page of a stopped bridge can start it again."""
import sys

from src.tiers import ROOT

SCHEME = "claudebridge"


def register_start_link(port: int) -> str | None:
    """Point the link, in the user's registry, at this folder's web.vbs. None where that cannot be done.
    The command has no "%1", so nothing from the link itself reaches the script."""
    if sys.platform != "win32":
        return None
    import winreg

    script = ROOT / "web.vbs"
    command = f'wscript.exe //B "{script}" start {int(port)}'
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{SCHEME}") as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:ClaudeBridge")
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
            with winreg.CreateKey(key, r"shell\open\command") as target:
                winreg.SetValueEx(target, "", 0, winreg.REG_SZ, command)
    except OSError:
        return None
    return f"{SCHEME}://start"
