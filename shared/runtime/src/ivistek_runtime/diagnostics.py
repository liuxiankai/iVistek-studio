"""Bounded transport telemetry and commissioning errors; no scene rules."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

DIAGNOSTIC_ERRORS = {
    "": "",
    "expired": "联调指令已过期；启动结果不确定时，请查询原请求编号。",
    "changed": "工位身份或配置已变化，请重新检查配置后联调。",
    "restarted": "平台已重启，未完成的联调已结束，请查询原检测请求。",
    "unavailable": "现场端口未就绪或平台连接已中断。",
    "connect_failed": "无法连接工位现场端口，请检查监听状态与地址。",
    "tls_error": "现场端口证书验证失败，请检查证书用途、信任链与地址。",
    "auth_failed": "现场通信认证失败，请检查工位应用的通信配置。",
    "timeout": "等待现场回复超时，请查询原检测请求，不要直接创建新请求。",
    "invalid_reply": "现场回复格式或会话身份不匹配。",
}


class FieldMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")
    controller_clients: int = Field(default=0, ge=0, le=8)
    twin_clients: int = Field(default=0, ge=0, le=8)
    last_command: Literal["", "start", "status", "stop", "subscribe"] = ""
    last_request_id: UUID | None = None
    last_command_at: float = Field(default=0, ge=0, allow_inf_nan=False)
    last_elapsed_ms: float = Field(default=0, ge=0, le=60000, allow_inf_nan=False)
    last_reply_code: int = Field(default=0, ge=0, le=599)
    last_delivery_at: float = Field(default=0, ge=0, allow_inf_nan=False)


# Full replies are retained only once. Log entries have bounded, truncated payloads.
MAX_LIVE_REPORT = 768 * 1024


class LiveControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_id: UUID
    transport: Literal["controller", "twin"]
    lease_seconds: float = Field(ge=0, le=15, allow_inf_nan=False)


class LiveEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sequence: int = Field(ge=1)
    at: float = Field(ge=0, allow_inf_nan=False)
    direction: Literal["sent", "received", "system"]
    kind: str = Field(max_length=40)
    request_id: str = Field(default="", max_length=36)
    payload: str = Field(default="", max_length=2048)
    truncated: bool = False


class LiveReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_id: UUID
    transport: Literal["controller", "twin"]
    state: Literal["connecting", "connected", "disconnected", "error"] = "connecting"
    error_code: str = Field(default="", max_length=40)
    sent: int = Field(default=0, ge=0)
    received: int = Field(default=0, ge=0)
    last_received_at: float = Field(default=0, ge=0, allow_inf_nan=False)
    request_id: str = Field(default="", max_length=36)
    reply_json: str = Field(default="{}", max_length=512 * 1024)
    events: list[LiveEvent] = Field(default_factory=list, max_length=40)
