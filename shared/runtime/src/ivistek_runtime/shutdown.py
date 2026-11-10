"""Cooperative stop requests also work for Windows processes without a console."""

import os
import threading
from collections.abc import Callable
from pathlib import Path


def watch_stop_file(stop: threading.Event, callback: Callable[[], None] | None = None) -> None:
    value = os.environ.get("IVISTEK_STOP_FILE")
    if not value:
        return
    path = Path(value)

    def watch() -> None:
        while not stop.wait(0.2):
            if path.exists():
                stop.set()
                if callback is not None:
                    callback()
                return

    threading.Thread(target=watch, name="shutdown-request", daemon=True).start()
