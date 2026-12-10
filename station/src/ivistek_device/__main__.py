import argparse
import csv
import logging
import os
import signal
import subprocess
import threading
import time
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import grpc
import psutil
from filelock import FileLock
from ivistek_contracts.v1 import inspection_pb2 as pb
from ivistek_contracts.v1 import inspection_pb2_grpc as rpc
from ivistek_runtime.config import Config, Endpoint, Node
from ivistek_runtime.rpc import OPTIONS, bind, connect, credentials
from ivistek_runtime.shutdown import watch_stop_file
from pydantic import Field

from .cameras import Cameras
from .control import Control


class DeviceConfig(Config):
    device_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    platform: Endpoint
    controller: Node

    @classmethod
    def read(cls, path: Path) -> "DeviceConfig":
        config = cls.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
        config.controller.data_dir = (path.parent / config.controller.data_dir).resolve()
        for endpoint in (config.platform, config.controller.endpoint):
            endpoint.token()
            if tls := endpoint.tls:
                tls.ca, tls.certificate, tls.key = (
                    (path.parent / p).resolve() for p in (tls.ca, tls.certificate, tls.key)
                )
        return config


def gpu_resources() -> list[pb.DeviceGpu]:
    try:
        output = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            timeout=3,
            check=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        devices = []
        for name, usage, used, total in csv.reader(
            output.stdout.splitlines(), skipinitialspace=True
        ):
            gpu = pb.DeviceGpu(name=name)
            if usage.isdecimal():
                gpu.utilization = int(usage)
            if used.isdecimal() and total.isdecimal():
                gpu.used_mib, gpu.total_mib = int(used), int(total)
            devices.append(gpu)
        return devices
    except (OSError, subprocess.SubprocessError, ValueError, csv.Error):
        return []


def run(
    config: DeviceConfig,
    stop: threading.Event,
    on_sync: Callable[[grpc.StatusCode], None] | None = None,
) -> None:
    node = config.controller
    node.data_dir.mkdir(parents=True, exist_ok=True)
    with (
        FileLock(node.data_dir / ".instance.lock", timeout=0),
        connect(config.platform) as channel,
        ThreadPoolExecutor(max_workers=8) as pool,
    ):
        link, cameras = rpc.DeviceLinkStub(channel), Cameras()
        control = Control(config.device_id, node, config.platform, link, cameras)
        server = grpc.server(pool, options=OPTIONS, maximum_concurrent_rpcs=16)
        rpc.add_InspectionControlServicer_to_server(control, server)
        bind(server, node)
        server.start()
        applied: dict[str, int] = {}
        gpus: list[pb.DeviceGpu] = []
        next_gpu_sample = 0.0
        last_error: grpc.StatusCode | None = None
        try:
            while not stop.is_set():
                if time.monotonic() >= next_gpu_sample:
                    gpus = gpu_resources()
                    next_gpu_sample = time.monotonic() + 10
                ram = psutil.virtual_memory()
                report = pb.DeviceReport(
                    device_id=config.device_id,
                    cpu_percent=psutil.cpu_percent(),
                    memory_total=ram.total,
                    memory_used=ram.total - ram.available,
                    gpus=gpus,
                    applied=applied,
                )
                try:
                    plan = link.Sync(report, timeout=5, metadata=credentials(config.platform))
                    control.apply(plan)
                    applied = {a.id: a.version for a in plan.applications}
                    if on_sync:
                        on_sync(grpc.StatusCode.OK)
                    if plan.snapshot_id:
                        sample = pb.CameraSample(
                            device_id=config.device_id, snapshot_id=plan.snapshot_id
                        )
                        try:
                            _, sample.jpeg = cameras.read(plan.snapshot_camera)
                        except ValueError as error:
                            sample.error = str(error)
                        link.Snapshot(sample, timeout=5, metadata=credentials(config.platform))
                    last_error = None
                except grpc.RpcError as error:
                    if on_sync:
                        on_sync(error.code())
                    if error.code() != last_error:
                        logging.warning("设备与平台同步失败 %s", error.code().name)
                        last_error = error.code()
                stop.wait(2)
        finally:
            server.stop(1).wait(3)
            control.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="iVistek 设备采集与上位机服务")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    stop = threading.Event()
    watch_stop_file(stop)
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    run(DeviceConfig.read(args.config), stop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
