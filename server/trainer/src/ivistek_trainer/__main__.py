"""Training service lifecycle under an exclusive instance lock."""

import argparse
import signal
import threading
from pathlib import Path

import grpc
from ivistek_contracts.v1.training_pb2_grpc import add_TrainingServicer_to_server
from ivistek_runtime.config import load
from ivistek_runtime.health import serve
from ivistek_runtime.shutdown import watch_stop_file

from .service import Training


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    deployment = load(args.config)
    node = deployment.nodes["trainer"]
    training = Training(node)
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    watch_stop_file(stop)

    def register(server: grpc.Server) -> None:
        training.store.prepare()
        add_TrainingServicer_to_server(training, server)

    with serve("trainer", node, register):
        training.start(prepared=True)
        try:
            print("trainer: training service started", flush=True)
            stop.wait()
        finally:
            training.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
