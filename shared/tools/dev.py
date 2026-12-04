"""Development process supervisor. Production service installation is a separate milestone."""

import argparse
import errno
import hashlib
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from http.client import HTTPException
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

import grpc
import psutil
from filelock import FileLock, Timeout
from ivistek_contracts.v1 import health_pb2 as messages
from ivistek_contracts.v1 import health_pb2_grpc as protocol
from ivistek_runtime.config import Deployment, Role, compose, load
from ivistek_runtime.rpc import connect, credentials

ROOT = Path(__file__).resolve().parents[2]


class StartupError(RuntimeError):
    """An actionable, credential-free message suitable for the startup console."""


def preflight_listeners(config: Deployment, web_port: int | None) -> None:
    listeners = [
        (f"{role} 服务", node.bind or node.endpoint.address) for role, node in config.nodes.items()
    ]
    if "platform" in config.nodes:
        host = f"[{config.web.host}]" if ":" in config.web.host else config.web.host
        listeners.append(("平台网页接口", f"{host}:{config.web.port}"))
    if web_port is not None:
        listeners.append(("网页开发服务", f"127.0.0.1:{web_port}"))
    # Keep probes open together to catch collisions between our own configured listeners.
    # These checks are advisory; the real services still handle bind races during startup.
    with ExitStack() as stack:
        for label, address in listeners:
            host, _, port = address.rpartition(":")
            try:
                candidates = socket.getaddrinfo(
                    host.strip("[]"), int(port), type=socket.SOCK_STREAM
                )
                failure: OSError | None = None
                for family, kind, protocol_number, _, target in candidates:
                    probe = socket.socket(family, kind, protocol_number)
                    try:
                        if os.name == "nt":
                            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                        probe.bind(target)
                    except OSError as error:
                        failure = error
                        probe.close()
                    else:
                        stack.enter_context(probe)
                        break
                else:
                    raise failure or OSError("No listener address")
            except OSError as error:
                code = getattr(error, "winerror", None) or error.errno
                if code in {errno.EACCES, errno.EPERM, 10013}:
                    reason = "系统禁止绑定，可能位于 Windows 保留端口范围；请在部署配置中更换端口"
                elif code in {errno.EADDRINUSE, 10048}:
                    reason = "端口已被占用或与本次其他服务重复；请关闭对应程序或更换端口"
                else:
                    reason = "监听地址不可用；请检查本机地址和部署配置"
                raise StartupError(f"{label}无法监听 {address}：{reason}。") from None


def interpreter(role: str) -> Path:
    side = "station" if role == "station" else "server"
    binary = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    path = ROOT / side / ".venv" / binary
    if not path.is_file():
        raise StartupError(f"缺少 {side} 的 Python 环境，请先在该目录执行 uv sync --frozen")
    return path


def stop_children(processes: list[subprocess.Popen[bytes]]) -> None:
    children: list[psutil.Process] = []
    for process in processes:
        if process.poll() is None:
            try:
                parent = psutil.Process(process.pid)
                children.extend(parent.children(recursive=True))
                children.append(parent)
            except psutil.NoSuchProcess:
                pass
    for child in children:
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    _, alive = psutil.wait_procs(children, timeout=4)
    for child in alive:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(alive, timeout=4)
    for process in processes:
        process.wait(timeout=5)


def web_command(config: Deployment, port: int) -> tuple[list[str], dict[str, str]]:
    if "platform" not in config.nodes:
        raise StartupError("工位端不启动网页，请使用服务端网页入口")
    node = shutil.which("node")
    vite = ROOT / "server/web/node_modules/vite/bin/vite.js"
    if not node or not vite.is_file():
        raise StartupError("请安装 Node.js，并在 server/web 执行 pnpm install --frozen-lockfile")
    if port == config.web.port:
        raise StartupError("网页开发端口不能与平台网关端口相同")
    host = f"[{config.web.host}]" if ":" in config.web.host else config.web.host
    return (
        [node, str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
        {
            **os.environ,
            "IVISTEK_API_URL": f"http://{host}:{config.web.port}",
        },
    )


def run(
    config: Deployment, paths: dict[Role, Path], stop_files: list[Path], web_port: int | None = None
) -> int:
    interpreters = {role: interpreter(role) for role in config.nodes}
    targets = [node.endpoint for node in config.targets().values()]
    if not config.remotes and all(endpoint.tls is None for endpoint in targets):
        for endpoint in targets:
            os.environ.setdefault(endpoint.token_env, secrets.token_urlsafe(48))
    for endpoint in targets:
        try:
            endpoint.token()
        except ValueError:
            raise StartupError(
                f"服务凭据 {endpoint.token_env} 未设置或格式无效，须为 32～512 位无空白 ASCII 字符。"
            ) from None
        if endpoint.tls:
            for cert in (endpoint.tls.ca, endpoint.tls.certificate, endpoint.tls.key):
                if not cert.is_file():
                    raise StartupError("TLS 文件未准备好，请检查配置中的证书、私钥及 CA 文件位置。")
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    processes: list[subprocess.Popen[bytes]] = []
    web = web_command(config, web_port) if web_port is not None else None
    preflight_listeners(config, web_port)
    roles = list(config.nodes)
    try:
        for role in config.nodes:
            processes.append(
                subprocess.Popen(
                    [
                        str(interpreters[role]),
                        "-m",
                        f"ivistek_{role}",
                        "--config",
                        str(paths[role].resolve()),
                    ],
                    cwd=ROOT,
                    env={**os.environ, "PYTHONUTF8": "1"},
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            )
        deadline = time.monotonic() + 20
        pending = set(config.nodes)
        with ExitStack() as stack:
            clients = {
                role: protocol.HealthStub(stack.enter_context(connect(node.endpoint)))
                for role, node in config.nodes.items()
            }
            while pending:
                if stop.is_set() or any(path.exists() for path in stop_files):
                    return 0
                exited = [
                    role
                    for role, process in zip(roles, processes, strict=True)
                    if process.poll() is not None
                ]
                if exited:
                    raise StartupError(
                        f"服务启动后退出：{', '.join(exited)}；请查看上方对应服务的错误。"
                    )
                if time.monotonic() >= deadline:
                    raise StartupError(
                        f"等待服务响应超时：{', '.join(sorted(pending))}；请检查这些服务的配置和运行状态。"
                    )
                for role in tuple(pending):
                    node = config.nodes[role]
                    try:
                        reply = clients[role].Check(
                            messages.HealthRequest(protocol_major=1),
                            metadata=credentials(node.endpoint),
                            timeout=0.25,
                        )
                        if (
                            reply.service_id != node.service_id
                            or reply.role != role
                            or reply.protocol_major != 1
                        ):
                            raise StartupError(
                                f"{role} 服务身份不匹配，请检查连接地址和 service_id。"
                            )
                        pending.remove(role)
                    except grpc.RpcError as error:
                        if error.code() not in (
                            grpc.StatusCode.UNAVAILABLE,
                            grpc.StatusCode.DEADLINE_EXCEEDED,
                        ):
                            raise StartupError(
                                f"{role} 服务认证检查失败，请检查服务凭据和证书。"
                            ) from None
                stop.wait(0.1)
        if any(p.poll() is not None for p in processes):
            raise StartupError("本机服务已经退出，请查看上方对应服务的错误。")
        if web:
            command, environment = web
            processes.append(
                subprocess.Popen(
                    command,
                    cwd=ROOT / "server/web",
                    env=environment,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
            )
            # Exercise the actual browser proxy, not just the Vite listener.
            opener = build_opener(ProxyHandler({}))
            probe = "/api/account/session"
            if config.web.public_origin:
                probe = "/"
            deadline = time.monotonic() + 30
            while True:
                if stop.is_set() or any(path.exists() for path in stop_files):
                    return 0
                if any(p.poll() is not None for p in processes) or time.monotonic() >= deadline:
                    raise StartupError("网页启动失败，请检查上方错误、网页端口和前端依赖。")
                try:
                    with opener.open(f"http://127.0.0.1:{web_port}{probe}", timeout=1):
                        break
                except (URLError, TimeoutError, OSError, HTTPException):
                    stop.wait(0.2)
            print(f"网页已启动：http://127.0.0.1:{web_port} （Ctrl+C 停止全部服务）", flush=True)
        print(f"READY services: {', '.join(config.nodes)} (connectivity only)", flush=True)
        while not stop.wait(0.25):
            if any(path.exists() for path in stop_files):
                return 0
            if any(p.poll() is not None for p in processes):
                raise StartupError(
                    "本机子服务退出，已停止本次启动的进程组；请查看上方对应服务的错误。"
                )
        return 0
    finally:
        stop_children(processes)


def main() -> int:
    parser = argparse.ArgumentParser()
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--server", action="store_true", help="仅启动服务端配置")
    selection.add_argument("--station", action="store_true", help="仅启动工位端配置")
    parser.add_argument(
        "--config",
        type=Path,
        action="append",
        help="本机配置文件，可重复指定；默认同时读取服务端和工位端配置",
    )
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--web", action="store_true", help="同时启动网页开发服务")
    parser.add_argument("--web-port", type=int, default=5173, help="网页端口，默认 5173")
    args = parser.parse_args()
    if args.config and (args.server or args.station):
        parser.error("--config 不能与 --server 或 --station 同时使用")
    if not 1024 <= args.web_port <= 65535:
        parser.error("网页端口须在 1024 到 65535 之间")
    try:
        paths = args.config or (
            [ROOT / "deploy/server.toml"]
            if args.server
            else [ROOT / "deploy/station.toml"]
            if args.station
            else [ROOT / "deploy/server.toml", ROOT / "deploy/station.toml"]
        )
        configs = [load(path) for path in paths]
        config = compose(configs)
        service_paths = {
            role: path for path, item in zip(paths, configs, strict=True) for role in item.nodes
        }
        # Lock by owned data directory, so combined and separate launchers cannot overlap.
        controls = []
        for node in config.nodes.values():
            identity = os.path.normcase(str(node.data_dir.resolve())).encode()
            control = (
                node.data_dir.parent / ".launchers" / hashlib.sha256(identity).hexdigest()[:20]
            )
            control.mkdir(parents=True, exist_ok=True)
            controls.append(control)
        if args.stop:
            for control in controls:
                (control / "stop").touch()
            return 0
        with ExitStack() as locks:
            for control in sorted(controls):
                locks.enter_context(FileLock(control / "lock", timeout=0))
            for control in controls:
                (control / "stop").unlink(missing_ok=True)
            return run(
                config,
                service_paths,
                [control / "stop" for control in controls],
                args.web_port if args.web else None,
            )
    except StartupError as error:
        print(f"启动失败：{error}", file=sys.stderr)
        return 1
    except Timeout:
        print(
            "启动失败：部分服务的数据目录已有启动器使用，请使用已有页面；需要重启时先停止对应启动器。",
            file=sys.stderr,
        )
        return 1
    except (ValueError, OSError, RuntimeError) as error:
        # Pydantic errors can include raw config. Do not print them to a shared terminal.
        if isinstance(error, FileNotFoundError):
            reason = "启动所需文件不存在，请检查配置文件及两端的依赖安装。"
        elif isinstance(error, PermissionError):
            reason = "没有权限读取启动文件或写入运行目录，请检查文件权限。"
        elif isinstance(error, ValueError):
            reason = "配置格式或字段不符合要求，请检查本机服务、外部连接、地址和数据目录。"
        else:
            reason = "进程或文件操作失败，请检查上方错误及运行目录。"
        print(
            f"启动失败：{reason}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
