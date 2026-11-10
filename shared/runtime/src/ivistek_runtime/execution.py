"""Worker launch commands for source development and compiled service executables."""

import sys


def compiled() -> bool:
    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def worker_command(module: str, switch: str, *arguments: str) -> list[str]:
    if launcher := getattr(sys, "_ivistek_worker_entry", None):
        return [sys.executable, "-I", "-B", str(launcher), module, *arguments]
    if compiled():
        return [sys.executable, switch, *arguments]
    return [sys.executable, "-u", "-m", module, *arguments]
