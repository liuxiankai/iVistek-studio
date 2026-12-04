"""Own only this installation's child processes; cooperate before forced shutdown."""

import logging
import logging.handlers
import os
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import grpc
import psutil
from filelock import FileLock, Timeout
from ivistek_contracts.v1 import health_pb2, health_pb2_grpc

from ..config import Deployment
from ..maintenance.models import MaintenanceError
from ..maintenance.preflight import check
from ..rpc import connect
from .state import Installation, deployment, environment, python, read


@contextmanager
def credentials_environment(config: Deployment, env: dict[str, str]) -> Iterator[None]:
    values = {
        node.endpoint.token_env: env[node.endpoint.token_env] for node in config.targets().values()
    }
    previous = {name: os.environ.get(name) for name in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def request_stop(root: Path, timeout: float = 40) -> None:
    (root / "control").mkdir(exist_ok=True, mode=0o700)
    (root / "control/stop").touch()
    try:
        with FileLock(root / "control/run.lock", timeout=timeout):
            pass
    except Timeout:
        raise MaintenanceError("停止超时，保留当前版本和数据；请检查运行日志后重试。") from None


def running(root: Path) -> bool:
    if not (root / "control").is_dir():
        return False
    try:
        with FileLock(root / "control/run.lock", timeout=0):
            return False
    except Timeout:
        return True


def _drain(stream: BinaryIO, logger: logging.Logger) -> None:
    # Binary pipe, bounded readline prevents an unbounded line from growing memory.
    try:
        while chunk := stream.readline(8192):
            logger.info(chunk.decode("utf-8", errors="replace").rstrip())
    finally:
        stream.close()


def stop_children(processes: list[subprocess.Popen[bytes]], stop_file: Path) -> None:
    owned: list[psutil.Process] = []
    for process in processes:
        if process.poll() is None:
            try:
                parent = psutil.Process(process.pid)
                owned.extend(parent.children(recursive=True))
                owned.append(parent)
            except psutil.NoSuchProcess:
                pass
    try:
        stop_file.touch()
        grace = 25
    except OSError:
        # A full/unavailable disk must not prevent cleanup of owned processes.
        grace = 0
    deadline = time.monotonic() + grace
    while any(process.poll() is None for process in processes) and time.monotonic() < deadline:
        time.sleep(0.1)
    for child in owned:
        try:
            if child.is_running():
                child.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(owned, timeout=3)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(alive, timeout=3)
    for process in processes:
        process.wait(timeout=5)


def wait_ready(
    config: Deployment,
    processes: list[subprocess.Popen[bytes]],
    env: dict[str, str],
    stop: threading.Event,
    stop_file: Path,
) -> None:
    pending = set(config.nodes)
    deadline = time.monotonic() + 45
    with credentials_environment(config, env), ExitStack() as stack:
        clients = {
            role: health_pb2_grpc.HealthStub(stack.enter_context(connect(node.endpoint)))
            for role, node in config.nodes.items()
        }
        while pending:
            if stop.is_set() or stop_file.exists():
                return
            if (
                any(process.poll() is not None for process in processes)
                or time.monotonic() > deadline
            ):
                raise MaintenanceError("服务启动失败或超时，请检查安装目录中的 logs。")
            for role in tuple(pending):
                node = config.nodes[role]
                try:
                    response = clients[role].Check(
                        health_pb2.HealthRequest(protocol_major=1),
                        timeout=0.3,
                        metadata=(("authorization", f"Bearer {env[node.endpoint.token_env]}"),),
                    )
                    if (response.role, response.service_id, response.protocol_major) != (
                        role,
                        node.service_id,
                        1,
                    ):
                        raise MaintenanceError("服务身份不匹配，已停止本次启动。")
                    pending.remove(role)
                except grpc.RpcError as error:
                    if error.code() not in {
                        grpc.StatusCode.UNAVAILABLE,
                        grpc.StatusCode.DEADLINE_EXCEEDED,
                    }:
                        raise MaintenanceError("服务认证失败，已停止本次启动。") from None
            stop.wait(0.1)


def run(root: Path, state: Installation | None = None, *, smoke: bool = False) -> int:
    """State override is used only for upgrade validation, before activation."""
    (root / "control").mkdir(exist_ok=True, mode=0o700)
    with FileLock(root / "control/run.lock", timeout=0):
        if not smoke and (root / "control/maintenance").exists():
            raise MaintenanceError("安装正在维护或上次维护未完成，请先完成升级或回滚。")
        state = state or read(root)
        config = deployment(root, state)
        env = environment(root, config)
        executable = python(root, state)
        if not executable.is_file():
            raise MaintenanceError("版本依赖未安装完整。")
        with credentials_environment(config, env):
            checks = check(config, root / "releases" / state.active)
        failures = [item for item in checks if item.state == "fail"]
        if failures:
            raise MaintenanceError(
                "启动检查未通过：" + "；".join(f"{item.name}：{item.message}" for item in failures)
            )
        stop_path = root / "control/stop"
        stop_path.unlink(missing_ok=True)
        child_stop = root / "control" / f"children-{uuid4().hex}.stop"
        env["IVISTEK_STOP_FILE"] = str(child_stop)
        if "platform" in config.nodes:
            env["IVISTEK_WEB_DIR"] = str(root / "releases" / state.active / "server/web/dist")
        stopped = threading.Event()
        previous_handlers = {}
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[sig] = signal.signal(sig, lambda *_: stopped.set())
        processes: list[subprocess.Popen[bytes]] = []
        readers: list[threading.Thread] = []
        handlers: list[logging.Handler] = []
        (root / "logs").mkdir(exist_ok=True, mode=0o700)
        try:
            # A whole deployment preflight is advisory; each service holds its own lock.
            for role in config.nodes:
                logger = logging.Logger(f"installation.{role}")
                handler = logging.handlers.RotatingFileHandler(
                    root / "logs" / f"{role}.log",
                    maxBytes=5 * 1024 * 1024,
                    backupCount=3,
                    encoding="utf-8",
                )
                handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
                logger.addHandler(handler)
                handlers.append(handler)
                process = subprocess.Popen(
                    [
                        str(executable),
                        "-m",
                        f"ivistek_{role}",
                        "--config",
                        str(root / state.config),
                    ],
                    cwd=root / "releases" / state.active,
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                processes.append(process)
                assert process.stdout is not None
                reader = threading.Thread(target=_drain, args=(process.stdout, logger), daemon=True)
                reader.start()
                readers.append(reader)
            wait_ready(config, processes, env, stopped, stop_path)
            if stopped.is_set() or stop_path.exists():
                if smoke:
                    raise MaintenanceError("版本验收被停止，未切换活动版本。")
                return 0
            if smoke:
                if "platform" in config.nodes:
                    from urllib.error import URLError
                    from urllib.parse import urlsplit
                    from urllib.request import ProxyHandler, Request, build_opener

                    host = f"[{config.web.host}]" if ":" in config.web.host else config.web.host
                    opener = build_opener(ProxyHandler({}))
                    headers = (
                        {"Host": urlsplit(config.web.public_origin).netloc}
                        if config.web.public_origin
                        else {}
                    )
                    deadline = time.monotonic() + 10
                    for route in ("/", "/projects"):
                        while True:
                            if (
                                stopped.is_set()
                                or stop_path.exists()
                                or any(p.poll() is not None for p in processes)
                            ):
                                raise MaintenanceError("正式网页验收中断。")
                            try:
                                with opener.open(
                                    Request(
                                        f"http://{host}:{config.web.port}{route}", headers=headers
                                    ),
                                    timeout=2,
                                ) as response:
                                    if (
                                        response.status != 200
                                        or "text/html"
                                        not in response.headers.get("content-type", "")
                                    ):
                                        raise MaintenanceError("正式网页验收失败。")
                                break
                            except (URLError, TimeoutError, OSError):
                                if time.monotonic() >= deadline:
                                    raise MaintenanceError("正式网页启动超时。") from None
                                stopped.wait(0.1)
                return 0
            print(f"READY {state.side}: {state.active}（仅表示进程连接可用）", flush=True)
            while not stopped.wait(0.25):
                if stop_path.exists():
                    return 0
                if any(process.poll() is not None for process in processes):
                    raise MaintenanceError("子服务退出，已停止同组进程，请检查 logs。")
            return 0
        finally:
            try:
                stop_children(processes, child_stop)
            finally:
                for reader in readers:
                    reader.join(timeout=5)
                for log_handler in handlers:
                    log_handler.close()
                for sig, previous in previous_handlers.items():
                    signal.signal(sig, previous)
                child_stop.unlink(missing_ok=True)
