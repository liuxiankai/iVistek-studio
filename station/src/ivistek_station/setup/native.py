"""First-run native wizard; after saving, the product supervisor owns all child processes."""

import signal
import threading
import webbrowser
from pathlib import Path
from typing import Literal

import grpc
from filelock import FileLock
from ivistek_contracts.v1.pairing_pb2 import PairingRequest
from ivistek_contracts.v1.pairing_pb2_grpc import StationPairingStub
from ivistek_runtime.config import Deployment
from ivistek_runtime.local_connection import find
from ivistek_runtime.maintenance.models import MaintenanceError
from ivistek_runtime.native_credentials import read_credentials, save_credentials
from ivistek_runtime.rpc import connect
from pydantic import Field

from .configuration import SetupError, build, revision, save
from .runtime import check, environment
from .web import Action, Setup, SetupServer


class ConnectAction(Action):
    method: Literal["local", "code", "saved", "credential"] = "local"
    code: str = Field(default="", max_length=64, repr=False)


class NativeSetup(Setup):
    asset_names = {"index.html": "native.html", "app.js": "native.js"}

    def __init__(self, path: Path, root: Path, assets: Path, error: str = "") -> None:
        super().__init__(path)
        self.root, self.assets, self.error = root, assets, error
        self.result: tuple[Deployment, dict[str, str]] | None = None
        self.saved = (
            read_credentials(root / "credentials.json")
            if (root / "credentials.json").exists()
            else {}
        )
        self.token = self.saved.get(self.base.remotes["platform"].endpoint.token_env, self.token)

    def state(self) -> dict[str, object]:
        value = super().state()
        value.update(native=True, error=self.error, complete=self.result is not None)
        return value

    def action(self, name: str, data: object) -> dict[str, object]:
        if name not in {"test", "start"} or self.result is not None:
            raise SetupError("请选择测试连接或连接并启动。")
        values = ConnectAction.model_validate(data)
        if revision(self.path) != values.revision or values.revision != self.revision:
            raise SetupError("配置已变化，请重新启动工位设置。")
        config = build(self.base, values.settings)
        if config.nodes["station"].data_dir != self.base.nodes["station"].data_dir:
            raise SetupError("此向导使用当前工位数据目录；迁移目录请停止工位后调整外部配置。")
        if (self.base.nodes["station"].data_dir / "registration.key").exists() and (
            config.remotes["platform"].service_id != self.base.remotes["platform"].service_id
        ):
            raise SetupError("已有工位身份不能改接其他平台；请为新平台创建独立工位配置。")
        token = values.token or self.token
        try:
            if values.method == "local":
                token = find(config.remotes["platform"])
            elif values.method == "code":
                # Enrollment is the only method accepting a short-lived capability.
                # connect still enforces TLS settings; normal health RPC then verifies
                # the returned credential and expected platform identity.
                with environment(config, "pairing-bootstrap-placeholder-00000000"):
                    with connect(config.remotes["platform"].endpoint) as channel:
                        result = StationPairingStub(channel).Exchange(
                            PairingRequest(
                                code=values.code.strip(),
                                station_id=config.nodes["station"].service_id,
                                platform_id=config.remotes["platform"].service_id,
                            ),
                            timeout=5,
                        )
                if result.platform_id != config.remotes["platform"].service_id:
                    raise SetupError("平台身份不匹配，请检查平台编号。")
                token = result.credential
            with environment(config, token):
                check(config)
        except MaintenanceError as error:
            raise SetupError(str(error)) from None
        except grpc.RpcError as error:
            messages = {
                grpc.StatusCode.UNAUTHENTICATED: "配对码无效、已使用或已过期，请在服务端重新生成。",
                grpc.StatusCode.PERMISSION_DENIED: "工位证书身份未获允许，请检查工位编号和服务端证书配置。",
                grpc.StatusCode.FAILED_PRECONDITION: "平台编号不匹配，请检查连接信息。",
                grpc.StatusCode.UNIMPLEMENTED: "服务端版本不支持配对码，请同时更新服务端。",
            }
            raise SetupError(
                messages.get(error.code(), "无法连接平台，请检查地址、服务状态和证书。")
            ) from None
        # A successful test consumes the code, but keeps its verified credential
        # only in this process so the next Start does not exchange it a second time.
        self.token = token
        if name == "start":
            credentials = {item.endpoint.token_env: token for item in config.targets().values()}
            with FileLock(self.root / "control/credentials.lock", timeout=0):
                self.revision = save(self.path, config, values.revision)
                try:
                    save_credentials(self.root / "credentials.json", credentials)
                except (OSError, MaintenanceError):
                    # Restore with the same conflict-safe writer; never clobber an
                    # external edit made after saving the candidate configuration.
                    self.revision = save(self.path, self.base, self.revision)
                    raise SetupError("连接信息未能保存，请检查数据目录权限后重试。") from None
            self.base = config
            self.result = config, credentials
        response = self.state()
        response["message"] = (
            "连接验证通过，点击连接并启动。配对码已兑换，无需再次输入。"
            if name == "test"
            else "连接信息已保存，正在启动工位。请到平台工位管理查看在线状态并配置视频源。"
        )
        return response


def run(
    path: Path, root: Path, bundle: Path, *, open_browser: bool = True, error: str = ""
) -> tuple[Deployment, dict[str, str]] | None:
    assets = bundle / "setup"
    if not assets.is_dir():
        assets = Path(__file__).parent / "static"
    setup = NativeSetup(path, root, assets, error)
    stopped = threading.Event()
    previous = {
        sig: signal.signal(sig, lambda *_: stopped.set()) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        with SetupServer(setup) as server:
            print(f"工位连接设置：{server.url}", flush=True)
            print("完成连接后会自动启动工位。Ctrl+C 或 --stop 可退出。", flush=True)
            if open_browser:
                try:
                    webbrowser.open(server.url)
                except webbrowser.Error:
                    print("请手动打开上方地址。", flush=True)
            while not stopped.is_set() and not (root / "control/stop").exists():
                server.handle_request()
                if setup.result is not None:
                    return setup.result
    finally:
        setup.close()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return None
