"""Station lifecycle with registration and supervised video capture."""

import argparse
import logging
import signal
import threading
from pathlib import Path

import grpc
from ivistek_runtime.config import load
from ivistek_runtime.health import serve
from ivistek_runtime.shutdown import watch_stop_file

from .agent import Agent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    config = load(args.config)
    node = config.nodes["station"]
    agent = Agent(node, config.targets()["platform"].endpoint)
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    watch_stop_file(stop)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    def prepare(server: grpc.Server) -> None:
        agent.prepare()

    with serve("station", node, prepare):
        agent.start()
        try:
            print("station: registration and video service started", flush=True)
            while not stop.wait(0.5):
                if agent.thread is not None and not agent.thread.is_alive():
                    return 1
        finally:
            agent.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
