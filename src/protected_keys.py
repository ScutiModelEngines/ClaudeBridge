"""How saved API keys are protected on this system: DPAPI on Windows, a key file elsewhere."""
import os

if os.name == "nt":
    from src.dpapi import protect, unprotect
else:
    from src.key_file import protect, unprotect

__all__ = ["protect", "unprotect"]
