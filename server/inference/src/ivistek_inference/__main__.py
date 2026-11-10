"""Inference service lifecycle under the service instance lock."""

import argparse
import signal
import threading
from pathlib import Path

import grpc
from ivistek_contracts.v1.inference_pb2_grpc import add_InferenceServicer_to_server
from ivistek_runtime.config import load
from ivistek_runtime.health import serve
from ivistek_runtime.shutdown import watch_stop_file

from .service import Inference


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    node = load(args.config).nodes["inference"]
    inference = Inference(node)
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    watch_stop_file(stop)

    def register(server: grpc.Server) -> None:
        inference.prepare()
        add_InferenceServicer_to_server(inference, server)

    try:
        with serve("inference", node, register):
            print("inference: inference service started", flush=True)
            stop.wait()
    finally:
        inference.engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
