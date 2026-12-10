"""Persistent service credentials for the native server launcher."""

import base64
import ctypes
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Literal

from .config import Deployment
from .installation.state import write_json
from .maintenance.models import MaintenanceError


def valid(value: object) -> bool:
    return (
        isinstance(value, str)
        and 32 <= len(value) <= 512
        and value.isascii()
        and not any(c.isspace() for c in value)
    )


def protect(data: bytes, *, decrypt: bool = False) -> bytes:
    """Windows DPAPI binds stored secrets to this OS account, without prompts."""
    if sys.platform != "win32":
        raise MaintenanceError("DPAPI 仅适用于 Windows。")
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    source, target = Blob(len(data), buffer), Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes = [
        ctypes.POINTER(Blob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(Blob),
    ]
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise MaintenanceError("无法读取或保存本机凭据，请确认 Windows 账户及其用户配置文件可用。")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


def read_credentials(path: Path) -> dict[str, str]:
    try:
        if path.stat().st_size > 64 * 1024:
            raise ValueError()
        raw = json.loads(path.read_text(encoding="utf-8"))
        if os.name == "nt":
            raw = json.loads(protect(base64.b64decode(raw["dpapi"], validate=True), decrypt=True))
        elif path.stat().st_mode & 0o077:
            raise ValueError()
        if not isinstance(raw, dict) or not all(valid(v) for v in raw.values()):
            raise ValueError()
        return raw
    except (OSError, ValueError, KeyError, TypeError):
        raise MaintenanceError(
            "本机凭据文件损坏或权限不正确；不会自动更换密钥，请恢复原文件。"
        ) from None


def save_credentials(path: Path, values: dict[str, str]) -> None:
    payload: object = values
    if os.name == "nt":
        payload = {"dpapi": base64.b64encode(protect(json.dumps(values).encode())).decode("ascii")}
    write_json(path, payload)


def prepare_credentials(root: Path, config: Deployment, side: Literal["server"]) -> dict[str, str]:
    """Caller holds the instance lock. Existing credentials always win over shell state."""
    path = root / "credentials.json"
    names = {node.endpoint.token_env for node in config.targets().values()}
    existing = read_credentials(path) if path.exists() else None
    if existing is not None:
        values = existing
    else:
        values = {}
        for name in names:
            supplied = os.environ.get(name)
            if supplied is not None:
                if not valid(supplied):
                    raise MaintenanceError(f"{name} 格式无效，请清除旧环境变量或提供有效凭据。")
                values[name] = supplied
            elif side == "server" and not config.remotes:
                values[name] = secrets.token_urlsafe(48)
            else:
                raise MaintenanceError("请设置远端服务所用的 RPC 凭据。")
    if set(values) != names:
        raise MaintenanceError("本机凭据与配置不匹配，请核对配置与凭据文件。")
    if existing is None:
        save_credentials(path, values)
    return values
