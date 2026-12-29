"""Local data directory and secret protection (Windows DPAPI with safe cross-platform fallback)."""

from __future__ import annotations

import base64
import ctypes
import os
import sys
from pathlib import Path

_APP_DIR_NAME = "hpoi-dl"
_DPAPI_PREFIX = "dpapi:"
_B64_PREFIX = "b64:"


def app_data_dir() -> Path:
    """Return the writable per-user application data directory."""
    override = os.environ.get("HPOI_DL_DATA_DIR", "").strip()
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(local_app_data) / _APP_DIR_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / _APP_DIR_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = Path(xdg) / _APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_encrypt(raw: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DataBlob(len(raw), in_buf)
    out_blob = _DataBlob()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "hpoi-dl",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_decrypt(cipher: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    in_buf = ctypes.create_string_buffer(cipher, len(cipher))
    in_blob = _DataBlob(len(cipher), in_buf)
    out_blob = _DataBlob()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect_secret(plaintext: str) -> str:
    """Encrypt a secret for local storage using Windows DPAPI when available."""
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    if sys.platform == "win32":
        try:
            encrypted = _dpapi_encrypt(raw)
            return _DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")
        except OSError:
            pass
    return _B64_PREFIX + base64.b64encode(raw).decode("ascii")


def unprotect_secret(stored: str) -> str:
    """Decrypt a locally stored secret."""
    if not stored:
        return ""
    if stored.startswith(_DPAPI_PREFIX):
        if sys.platform != "win32":
            return ""
        try:
            raw = base64.b64decode(stored[len(_DPAPI_PREFIX) :])
            return _dpapi_decrypt(raw).decode("utf-8")
        except Exception:  # noqa: BLE001
            return ""
    if stored.startswith(_B64_PREFIX):
        try:
            return base64.b64decode(stored[len(_B64_PREFIX) :]).decode("utf-8")
        except Exception:  # noqa: BLE001
            return ""
    return stored
