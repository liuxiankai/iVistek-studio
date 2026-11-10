"""Shared command-line lifecycle, without dispatching business code across packages."""

import argparse
import signal
import threading
from pathlib import Path

from .config import Role, load
from .health import serve


def run(role: Role) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    deployment = load(args.config)
    if role not in deployment.nodes:
        parser.error("配置中没有声明此本机服务")
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    with serve(role, deployment.nodes[role]):
        print(f"{role}: health service started", flush=True)
        stop.wait()
    return 0
