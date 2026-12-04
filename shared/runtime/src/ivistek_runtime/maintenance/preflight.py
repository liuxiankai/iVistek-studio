"""Readiness checks are advisory and never start or stop application processes."""

import os
import socket
import ssl
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import grpc
from filelock import FileLock, Timeout
from ivistek_contracts.v1 import health_pb2, health_pb2_grpc

from ..config import Deployment
from ..rpc import connect, credentials
from .backup import absolute
from .models import INCOMPLETE, MaintenanceError


@dataclass(frozen=True)
class Check:
    name: str
    state: Literal["pass", "fail", "notice"]
    message: str

    def json(self) -> dict[str, str]:
        return asdict(self)


def check(
    config: Deployment,
    project: Path,
    *,
    connections: bool = False,
    native_runtime: Path | None = None,
) -> list[Check]:
    results: list[Check] = []
    temporary_credentials = not config.remotes and all(
        not item.endpoint.tls for item in config.nodes.values()
    )
    for name in {item.endpoint.token_env for item in config.targets().values()}:
        endpoint = next(
            item.endpoint for item in config.targets().values() if item.endpoint.token_env == name
        )
        try:
            endpoint.token()
            results.append(Check(f"凭据 {name}", "pass", "格式有效；未输出凭据内容。"))
        except ValueError:
            if temporary_credentials and name not in os.environ:
                results.append(
                    Check(
                        f"凭据 {name}",
                        "notice",
                        "未设置；同机组合开发启动可生成临时凭据，分开启动前需显式设置。",
                    )
                )
            else:
                results.append(
                    Check(f"凭据 {name}", "fail", "请设置 32～512 位无空白 ASCII 服务凭据。")
                )
    for role, remote in config.targets().items():
        if tls := remote.endpoint.tls:
            try:
                context = ssl.create_default_context(cafile=tls.ca)
                context.load_cert_chain(tls.certificate, tls.key, password=lambda: "")
                results.append(
                    Check(
                        f"{role} 证书",
                        "pass",
                        "证书、私钥与 CA 可加载；有效期、地址及对端授权仍需握手验证。",
                    )
                )
            except (OSError, ValueError):
                results.append(
                    Check(f"{role} 证书", "fail", "证书不可读取、格式无效或私钥不匹配。")
                )
    for role, node in config.nodes.items():
        side = "station" if role == "station" else "server"
        binary = (
            project / side / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        if native_runtime is not None:
            binary = native_runtime / ("python.exe" if os.name == "nt" else "python")
        results.append(
            Check(
                f"{side} Python 环境",
                "pass" if binary.is_file() else "fail",
                "环境已存在；依赖版本以所属端锁文件为准。"
                if binary.is_file()
                else f"请先在 {side} 安装锁定依赖。",
            )
        )
        try:
            root = absolute(node.data_dir)
            if (root / INCOMPLETE).exists():
                raise MaintenanceError("检测到未完成恢复，请保留当前目录并向新的空目录恢复。")
            if root.exists():
                lock_path = root / ".instance.lock"
                if lock_path.is_symlink():
                    raise MaintenanceError("服务锁文件不能是符号链接。")
                with FileLock(lock_path, timeout=0):
                    pass
            probe = root
            while not probe.exists():
                probe = probe.parent
            with tempfile.TemporaryFile(dir=probe) as output:
                output.write(b"ivistek-preflight")
                output.flush()
            results.append(
                Check(
                    f"{role} 数据目录",
                    "pass",
                    "目录可写且实例锁空闲。" if root.exists() else "目标目录尚未创建，父目录可写。",
                )
            )
        except Timeout:
            results.append(
                Check(
                    f"{role} 数据目录", "fail", "数据目录正在使用；启动或离线维护前先停止对应服务。"
                )
            )
        except MaintenanceError as error:
            results.append(Check(f"{role} 数据目录", "fail", str(error)))
        except OSError:
            results.append(
                Check(f"{role} 数据目录", "fail", "目录不可访问或不可写，请检查路径与权限。")
            )
    listeners = [
        (str(role), node.bind or node.endpoint.address) for role, node in config.nodes.items()
    ]
    if "platform" in config.nodes:
        host = f"[{config.web.host}]" if ":" in config.web.host else config.web.host
        listeners.append(("平台 HTTP", f"{host}:{config.web.port}"))
    with ExitStack() as probes:
        for label, address in listeners:
            host, _, port = address.rpartition(":")
            try:
                candidates = socket.getaddrinfo(
                    host.strip("[]"), int(port), type=socket.SOCK_STREAM
                )
                for family, kind, protocol, _, address_info in candidates:
                    probe_socket = socket.socket(family, kind, protocol)
                    try:
                        if sys.platform == "win32":
                            probe_socket.setsockopt(
                                socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1
                            )
                        else:
                            # Like the HTTP server, tolerate connections left in TIME_WAIT.
                            probe_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        probe_socket.bind(address_info)
                        probe_socket.listen(1)
                    except OSError:
                        probe_socket.close()
                    else:
                        probes.enter_context(probe_socket)
                        break
                else:
                    raise OSError()
                results.append(Check(f"{label} 监听", "pass", f"{address} 当前可绑定。"))
            except OSError:
                results.append(
                    Check(
                        f"{label} 监听",
                        "fail",
                        f"{address} 无法绑定，请检查端口占用、本机地址或系统保留端口。",
                    )
                )
    if connections:
        for role, remote in config.remotes.items():
            try:
                with connect(remote.endpoint) as channel:
                    reply = health_pb2_grpc.HealthStub(channel).Check(
                        health_pb2.HealthRequest(protocol_major=1),
                        timeout=3,
                        metadata=credentials(remote.endpoint),
                    )
                if (reply.role, reply.service_id, reply.protocol_major) != (
                    role,
                    remote.service_id,
                    1,
                ):
                    raise ValueError()
                results.append(
                    Check(f"外部 {role}", "pass", "认证与服务身份验证通过，仅代表连接可用。")
                )
            except (grpc.RpcError, ValueError, OSError):
                results.append(
                    Check(
                        f"外部 {role}", "fail", "无法验证连接，请检查服务、凭据、证书及服务身份。"
                    )
                )
    return results
