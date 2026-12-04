"""Worker launch commands for source development and compiled service executables."""

import subprocess
import sys

if sys.platform == "win32":
    NO_WINDOW = subprocess.CREATE_NO_WINDOW
else:
    NO_WINDOW = 0


def compiled() -> bool:
    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def worker_command(module: str, switch: str, *arguments: str) -> list[str]:
    if launcher := getattr(sys, "_ivistek_worker_entry", None):
        return [sys.executable, "-I", "-B", str(launcher), module, *arguments]
    if compiled():
        return [sys.executable, switch, *arguments]
    return [sys.executable, "-u", "-m", module, *arguments]
