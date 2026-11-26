"""Entry dispatch for native business packages hosted by the bundled Python runtime."""

import importlib
import multiprocessing
import os
import sys
from pathlib import Path

ENTRIES = {
    "platform": "ivistek_platform.__main__",
    "trainer": "ivistek_trainer.__main__",
    "inference": "ivistek_inference.__main__",
    "station": "ivistek_station.__main__",
    "ivistek_trainer.worker": "ivistek_trainer.worker",
    "ivistek_station.capture_worker": "ivistek_station.capture_worker",
}


def main() -> int:
    multiprocessing.freeze_support()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    if len(sys.argv) < 2 or sys.argv[1] not in {*ENTRIES, "iVistek-server", "iVistek-station"}:
        print("Choose a bundled service: platform, trainer, inference, station", file=sys.stderr)
        return 2
    role = sys.argv.pop(1)
    root = Path(sys.executable).resolve().parent.parent
    if role in {"iVistek-server", "iVistek-station"}:
        from .native_product import main as product_main

        return product_main("server" if role == "iVistek-server" else "station", root)
    if role == "platform":
        os.environ.setdefault("IVISTEK_WEB_DIR", str(root / "web"))
    entry = importlib.import_module(ENTRIES[role])
    result = entry.main()
    return 0 if result is None else int(result)
