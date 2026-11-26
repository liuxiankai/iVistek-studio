from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from ivistek_runtime.video import MAX_CAPTURE_FPS, MAX_FRAME_DIMENSION, MIN_FRAME_WIDTH
from pydantic import Field, StringConstraints, model_validator

from ..projects.models import Input

ERRORS = {
    "": "",
    "open_failed": "无法打开视频源，请检查地址、账号、文件和网络。",
    "read_failed": "读取画面失败，正在重新连接。",
    "file_missing": "工位电脑上找不到视频文件，请检查路径。",
    "invalid_video": "视频无法解码或尺寸超出限制。",
    "worker_stopped": "采集进程中断，正在重新启动。",
    "capture_timeout": "视频源响应超时，正在重新连接。",
    "video_encode_failed": "视频编码失败，请检查工位运行环境和视频源。",
    "engine_missing": "工位视频采集依赖未安装或无法加载。",
    "config_invalid": "工位无法应用当前配置，请检查版本与配置。",
    "frame_too_large": "预览画面超过大小限制，请降低预览尺寸。",
}
STATES = {"idle", "connecting", "live", "retrying", "ended", "error", "disabled"}
FIELD_ERRORS = {
    "": "",
    "listen_failed": "通信端口无法监听，请检查端口占用、本机地址和证书。",
    "tls_required": "跨电脑通信监听需要在工位部署配置中准备 TLS 证书。",
    "invalid_config": "现场通信配置无效，请重新保存或升级工位程序。",
    "platform_unavailable": "平台连接中断，现场指令已暂停。",
}


class SourceInput(Input):
    id: UUID
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["file", "rtsp", "image"]
    address: str = Field(min_length=1, max_length=2048)
    username: str = Field(default="", max_length=200)
    # null keeps the existing password; empty explicitly clears it.
    password: Annotated[str, StringConstraints(strip_whitespace=False)] | None = Field(
        default=None, max_length=500, repr=False
    )
    enabled: bool = True
    loop: bool = True
    preview_fps: int = Field(default=15, ge=1, le=MAX_CAPTURE_FPS)
    preview_width: int = Field(default=1280, ge=MIN_FRAME_WIDTH, le=MAX_FRAME_DIMENSION)

    @model_validator(mode="after")
    def source(self) -> "SourceInput":
        if any(ord(c) < 32 for c in self.address):
            raise ValueError("视频源地址包含控制字符")
        if self.kind == "rtsp":
            try:
                parsed = urlsplit(self.address)
                if (
                    parsed.scheme != "rtsp"
                    or not parsed.hostname
                    or parsed.username is not None
                    or parsed.password is not None
                    or parsed.fragment
                    or (parsed.port is not None and parsed.port < 1)
                ):
                    raise ValueError("请填写不含账号密码的 rtsp:// 地址，凭据填写在单独字段")
            except ValueError as error:
                raise ValueError("RTSP 地址无效，账号密码请填写在单独字段") from error
        else:
            path = (
                PureWindowsPath(self.address)
                if ":" in self.address or "\\" in self.address
                else PurePosixPath(self.address)
            )
            if (
                not path.is_absolute()
                or self.address.startswith(("\\\\", "//"))
                or path.suffix.lower()
                not in (
                    {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
                    if self.kind == "image"
                    else {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
                )
            ):
                raise ValueError("请填写工位电脑上的本地文件完整路径，扩展名须与来源类型一致")
            if self.username or self.password:
                raise ValueError("视频文件不需要账号密码")
        return self


class StationConfigInput(Input):
    revision: int = Field(ge=0)
    request_id: UUID
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    sources: list[SourceInput] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def unique(self) -> "StationConfigInput":
        if len({source.id for source in self.sources}) != len(self.sources):
            raise ValueError("视频源编号重复")
        if len({source.name.casefold() for source in self.sources}) != len(self.sources):
            raise ValueError("视频源名称不能重复")
        return self
