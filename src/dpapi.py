"""Keys protected with Windows DPAPI for the current user, as PowerShell's ConvertFrom-SecureString writes them.

The hex of a DPAPI blob whose plaintext is UTF-16LE, so PowerShell reads back what we write and we read back what
PowerShell writes. A key is never logged or printed.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

try:  # CryptProtectData and CryptUnprotectData are Windows-only.
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
except OSError:
    _crypt32 = None
    _kernel32 = None


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def unprotect(hex_blob: str) -> str | None:
    """Decrypt a DPAPI-protected key; None when it cannot be decrypted."""
    if _crypt32 is None:
        return None
    try:
        data = bytes.fromhex(hex_blob)
    except ValueError:
        return None
    blob_in = _DataBlob(len(data), (ctypes.c_byte * len(data)).from_buffer_copy(data))
    blob_out = _DataBlob()
    if not _crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        return None
    try:
        if blob_out.cbData == 0 or not blob_out.pbData:
            return None
        plain = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if _kernel32 is not None:
            _kernel32.LocalFree(blob_out.pbData)
    try:
        return plain.decode("utf-16-le")
    except UnicodeDecodeError:
        return None


def protect(text: str) -> str | None:
    """CryptProtectData (current user) of UTF-16LE text as hex, the format
    ConvertTo-SecureString reads back and ConvertFrom-SecureString writes. None on failure."""
    if _crypt32 is None:
        return None
    data = text.encode("utf-16-le")
    blob_in = _DataBlob(len(data), (ctypes.c_byte * len(data)).from_buffer_copy(data))
    blob_out = _DataBlob()
    if not _crypt32.CryptProtectData(
        ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
    ):
        return None
    try:
        if blob_out.cbData == 0 or not blob_out.pbData:
            return None
        return bytes(ctypes.string_at(blob_out.pbData, blob_out.cbData)).hex()
    finally:
        if _kernel32 is not None:
            _kernel32.LocalFree(blob_out.pbData)
