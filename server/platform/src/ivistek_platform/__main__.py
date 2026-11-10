"""Platform gateway and RPC process."""

import argparse
import threading
from pathlib import Path

import uvicorn
from ivistek_runtime.config import load
from ivistek_runtime.shutdown import watch_stop_file

from .app import create_app


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    config = load(args.config)
    server = uvicorn.Server(
        uvicorn.Config(create_app(config), host=config.web.host, port=config.web.port)
    )
    stopped = threading.Event()
    watch_stop_file(stopped, lambda: setattr(server, "should_exit", True))
    try:
        server.run()
    finally:
        stopped.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
