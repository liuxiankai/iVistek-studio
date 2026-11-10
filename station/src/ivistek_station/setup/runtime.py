"""Bounded connection checks and the setup window's station lifecycle."""

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import grpc
from filelock import Timeout
from ivistek_contracts.v1 import health_pb2 as pb
from ivistek_contracts.v1.health_pb2_grpc import HealthStub
from ivistek_runtime.config import Deployment
from ivistek_runtime.health import serve
from ivistek_runtime.rpc import connect, credentials

from ..agent import Agent
from .configuration import SetupError


@contextmanager
def environment(config: Deployment, token: str) -> Iterator[None]:
    names = {target.endpoint.token_env for target in config.targets().values()}
    previous = {name: os.environ.get(name) for name in names}
    try:
        for name in names:
            os.environ[name] = token
        for target in config.targets().values():
            target.endpoint.token()
        yield
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def check(config: Deployment) -> None:
    target = config.remotes["platform"]
    for item in config.targets().values():
        if tls := item.endpoint.tls:
            if any(not Path(value).is_file() for value in tls.model_dump().values()):
                raise SetupError("证书文件不存在，请检查工位电脑上的证书路径。")
    try:
        with connect(target.endpoint) as channel:
            reply = HealthStub(channel).Check(
                pb.HealthRequest(protocol_major=1), timeout=5, metadata=credentials(target.endpoint)
            )
        if (reply.service_id, reply.role, reply.protocol_major) != (
            target.service_id,
            "platform",
            1,
        ):
            raise SetupError("已连接到其他服务，请检查平台编号和连接地址。")
    except grpc.RpcError as error:
        messages = {
            grpc.StatusCode.UNAUTHENTICATED: "接入凭据不匹配，请确认与服务端使用相同凭据。",
            grpc.StatusCode.PERMISSION_DENIED: "证书身份未获允许，请检查平台允许的工位证书身份。",
            grpc.StatusCode.FAILED_PRECONDITION: "服务通信版本不匹配，请更新两端程序。",
        }
        raise SetupError(
            messages.get(error.code(), "无法连接平台，请检查服务是否启动、地址、网络和证书。")
        ) from None


class Runtime:
    def __init__(self, config: Deployment, token: str) -> None:
        self.config, self.token = config, token
        self.agent: Agent | None = None
        self.error = ""
        self.ready = threading.Event()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name="station-setup-runtime")

    def start(self) -> None:
        self.thread.start()
        if not self.ready.wait(8):
            self.close()
            raise SetupError("启动工位超时，请检查配置和端口。")
        if self.error:
            self.close()
            raise SetupError(self.error)

    def run(self) -> None:
        try:
            with environment(self.config, self.token):
                node = self.config.nodes["station"]
                agent = Agent(node, self.config.remotes["platform"].endpoint)
                self.agent = agent
                with serve("station", node, lambda _: agent.prepare()):
                    agent.start()
                    self.ready.set()
                    try:
                        while not self.stop.wait(0.2):
                            if agent.thread is None or not agent.thread.is_alive():
                                raise SetupError("工位运行中断，请停止后重试。")
                    finally:
                        agent.close()
        except Timeout:
            self.error = "工位已被其他启动窗口运行，请先从原窗口停止，再使用本设置页启动。"
        except SetupError as error:
            self.error = str(error)
        except Exception:
            self.error = "工位启动失败，请检查端口占用、身份文件、目录权限及证书。"
        finally:
            self.token = ""
            self.ready.set()

    def close(self) -> None:
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(22)
        if self.thread.is_alive():
            raise SetupError("工位仍在停止，请稍后重试，暂时不能修改配置。")

    def status(self) -> dict[str, object]:
        running = self.thread.is_alive()
        state = self.agent.connection_state if self.agent else ""
        message = "工位已停止。"
        connected = running and state == "connected" and not self.stop.is_set()
        if connected:
            message = "注册成功，工位已在线。请在平台的工位管理中配置视频源。"
        elif running:
            message = "正在连接平台并注册工位…"
            if "PERMISSION_DENIED" in state:
                message = "注册被拒绝：请检查工位编号、注册身份及证书身份是否一致。"
            elif "FAILED_PRECONDITION" in state:
                message = "工位编号已有在线实例。请停止旧实例，等待约 12 秒后自动重连。"
            elif "UNAUTHENTICATED" in state:
                message = "接入凭据不匹配，请停止工位并重新填写。"
            elif "unavailable" in state:
                message = "平台连接中断，正在重试。请检查服务、网络和证书。"
            elif state == "configuration rejected":
                message = "工位已连接，但运行配置无法应用，请检查两端版本。"
        return {"running": running, "connected": connected, "message": self.error or message}
