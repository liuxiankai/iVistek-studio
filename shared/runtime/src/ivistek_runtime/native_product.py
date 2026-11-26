"""Two product entry points for native bundles; service boundaries remain RPC."""

import argparse
import importlib
import logging
import logging.handlers
import os
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Literal
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from filelock import FileLock, Timeout

from .config import Deployment, Endpoint, Node, Remote, Role, load
from .installation.releases import write_config
from .installation.supervisor import (
    _drain,
    credentials_environment,
    request_stop,
    stop_children,
    wait_ready,
)
from .maintenance.models import MaintenanceError
from .maintenance.preflight import check
from .native_credentials import export_pairing, prepare_credentials
from .native_job import WindowsJob

Side = Literal["server", "station"]


def default_config(bundle: Path, side: Side) -> Deployment:
    roles: tuple[Role, ...] = (
        ("platform", "trainer", "inference") if side == "server" else ("station",)
    )
    ports = {"platform": 45101, "trainer": 45102, "inference": 45103, "station": 45104}
    nodes = {
        role: Node(
            service_id=f"{role}-local" if role != "station" else f"station-{uuid4().hex[:12]}",
            data_dir=bundle / "var" / role,
            endpoint=Endpoint(address=f"127.0.0.1:{ports[role]}"),
        )
        for role in roles
    }
    return Deployment(
        nodes=nodes,
        remotes={
            "platform": Remote(
                service_id="platform-local", endpoint=Endpoint(address="127.0.0.1:45101")
            )
        }
        if side == "station"
        else {},
    )


def configure(bundle: Path, side: Side, explicit: Path | None) -> tuple[Path, Deployment, Path]:
    path = (explicit or bundle / "config.toml").resolve()
    if explicit is None:
        with FileLock(path.with_suffix(".toml.setup.lock"), timeout=10):
            if not path.exists():
                write_config(path, default_config(bundle, side))
                print(f"已创建本机配置：{path}", flush=True)
    config = load(path)
    roles = set(config.nodes)
    if (side == "server" and ("platform" not in roles or "station" in roles)) or (
        side == "station" and roles != {"station"}
    ):
        raise MaintenanceError(
            "启动入口与配置所属端不一致。服务端只管理平台、训练、推理；工位端只管理工位。"
        )
    primary = config.nodes["platform" if side == "server" else "station"]
    root = primary.data_dir / ".launcher"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / "control").mkdir(exist_ok=True, mode=0o700)
    return path, config, root


def wait_web(
    config: Deployment,
    processes: list[subprocess.Popen[bytes]],
    stop: threading.Event,
    stop_path: Path,
) -> str:
    host = f"[{config.web.host}]" if ":" in config.web.host else config.web.host
    url = f"http://{host}:{config.web.port}"
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 15
    while not stop.is_set() and not stop_path.exists():
        if any(p.poll() is not None for p in processes):
            raise MaintenanceError("网页启动期间有服务退出，请检查日志。")
        try:
            with opener.open(url, timeout=1) as response:
                if response.status == 200 and "text/html" in response.headers.get(
                    "content-type", ""
                ):
                    return url
        except (URLError, OSError, TimeoutError):
            pass
        if time.monotonic() >= deadline:
            raise MaintenanceError("网页启动超时，请检查发布包 web 目录和平台日志。")
        stop.wait(0.1)
    return ""


def run_services(
    bundle: Path,
    path: Path,
    config: Deployment,
    root: Path,
    values: dict[str, str],
    *,
    browser: bool,
) -> int:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("PYTHON")
        and key not in {"VIRTUAL_ENV", "IVISTEK_STOP_FILE", "IVISTEK_WEB_DIR"}
    }
    env.update(values)
    env["IVISTEK_WEB_DIR"] = str(bundle / "web")
    with credentials_environment(config, env):
        failures = [
            item
            for item in check(config, bundle, native_runtime=bundle / "runtime", connections=True)
            if item.state == "fail"
        ]
    if failures:
        raise MaintenanceError(
            "启动检查未通过：" + "；".join(f"{item.name}：{item.message}" for item in failures)
        )
    if "platform" in config.nodes and not (bundle / "web/index.html").is_file():
        raise MaintenanceError("正式网页文件缺失，请保留完整发布目录。")
    stop_path = root / "control/stop"
    child_stop = root / "control" / f"children-{uuid4().hex}.stop"
    env["IVISTEK_STOP_FILE"] = str(child_stop)
    stopped = threading.Event()
    previous = {}
    processes: list[subprocess.Popen[bytes]] = []
    readers: list[threading.Thread] = []
    handlers: list[logging.Handler] = []
    logs = root / "logs"
    logs.mkdir(exist_ok=True, mode=0o700)
    job = WindowsJob()
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, lambda *_: stopped.set())
        for role in ("trainer", "inference", "platform", "station"):
            if role not in config.nodes:
                continue
            if stopped.is_set() or stop_path.exists():
                return 0
            logger = logging.Logger(f"native.{role}")
            handler = logging.handlers.RotatingFileHandler(
                logs / f"{role}.log", maxBytes=5 * 1024**2, backupCount=3, encoding="utf-8"
            )
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            logger.addHandler(handler)
            handlers.append(handler)
            process = subprocess.Popen(
                [
                    str(bundle / "runtime/python.exe"),
                    "-I",
                    "-B",
                    str(bundle / "launch.py"),
                    role,
                    "--config",
                    str(path),
                ],
                cwd=bundle,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            processes.append(process)
            job.assign(process)
            assert process.stdout is not None
            reader = threading.Thread(target=_drain, args=(process.stdout, logger), daemon=True)
            reader.start()
            readers.append(reader)
        wait_ready(config, processes, env, stopped, stop_path)
        if stopped.is_set() or stop_path.exists():
            return 0
        url = wait_web(config, processes, stopped, stop_path) if "platform" in config.nodes else ""
        if stopped.is_set() or stop_path.exists():
            return 0
        print(f"服务已启动。日志：{logs}\n按 Ctrl+C 正常停止。", flush=True)
        if url:
            print(f"网页：{url}", flush=True)
            if browser:
                try:
                    webbrowser.open(url)
                except webbrowser.Error:
                    print("无法自动打开浏览器，请手动访问上方地址。", flush=True)
        while not stopped.wait(0.25):
            if stop_path.exists():
                return 0
            if any(p.poll() is not None for p in processes):
                raise MaintenanceError(f"子服务退出，本次启动的服务将一并停止。请检查：{logs}")
        return 0
    finally:
        try:
            stop_children(processes, child_stop)
        finally:
            job.close()
            for reader in readers:
                reader.join(timeout=5)
            for log_handler in handlers:
                log_handler.close()
            for sig, old in previous.items():
                signal.signal(sig, old)
            child_stop.unlink(missing_ok=True)


def main(side: Side, bundle: Path) -> int:
    parser = argparse.ArgumentParser(
        description="iVistek 服务端" if side == "server" else "iVistek 工位端"
    )
    parser.add_argument("--config", type=Path, help="外部配置文件；默认首次创建本机配置")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开网页")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="正常停止此配置启动的服务")
    if side == "server":
        action.add_argument(
            "--export-pairing", type=Path, help="导出工位配对文件（包含通信凭据，须妥善保管）"
        )
    else:
        action.add_argument("--pairing-file", type=Path, help="首次启动时导入服务端的配对文件")
        action.add_argument("--setup", action="store_true", help="打开工位连接设置")
    args = parser.parse_args()
    try:
        path, config, root = configure(bundle, side, args.config)
        if args.stop:
            request_stop(root)
            print("服务已停止。", flush=True)
            return 0
        export = getattr(args, "export_pairing", None)
        if export is not None:
            with FileLock(root / "control/credentials.lock", timeout=0):
                values = prepare_credentials(root, config, side)
                export_pairing(export.resolve(), config, values)
            print(
                f"配对文件已导出：{export.resolve()}\n此文件包含通信凭据，请仅交给对应工位。",
                flush=True,
            )
            return 0
        with FileLock(root / "control/run.lock", timeout=0):
            # Clear only the previous run's stop request, before initialization.
            # A new request arriving during preflight must remain effective.
            (root / "control/stop").unlink(missing_ok=True)
            guided = side == "station" and (
                getattr(args, "setup", False)
                or (not args.no_browser and getattr(args, "pairing_file", None) is None)
            )
            needs_setup = getattr(args, "setup", False)
            error = ""
            values = {}
            try:
                with FileLock(root / "control/credentials.lock", timeout=0):
                    values = prepare_credentials(
                        root, config, side, getattr(args, "pairing_file", None)
                    )
            except MaintenanceError as failure:
                if not guided:
                    raise
                needs_setup, error = True, str(failure)
                if not (root / "credentials.json").exists() and "尚未配对" in error:
                    error = ""
            while True:
                if needs_setup:
                    wizard = importlib.import_module("ivistek_station.setup.native")
                    result = wizard.run(
                        path, root, bundle, open_browser=not args.no_browser, error=error
                    )
                    if result is None:
                        return 0
                    config, values = result
                try:
                    return run_services(
                        bundle, path, config, root, values, browser=not args.no_browser
                    )
                except MaintenanceError as failure:
                    if not guided:
                        raise
                    needs_setup, error = True, str(failure)
    except Timeout:
        print("此配置正在运行或初始化，请勿重复启动。", file=sys.stderr, flush=True)
    except MaintenanceError as error:
        print(str(error), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        print("启动失败：请检查配置文件、发布目录完整性及读写权限。", file=sys.stderr, flush=True)
    return 1
