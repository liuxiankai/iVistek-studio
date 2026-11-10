"""Versioned field transport envelopes; no model, part or scene logic."""

import ipaddress
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .routing import Attributes

MAX_COMMAND = 8192
MAX_REPLY = 512 * 1024
MAX_IMAGE_REPLY = 1536 * 1024


class FieldConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    host: str = "127.0.0.1"
    tcp_port: int = Field(default=18800, ge=1024, le=65535, strict=True)
    twin_enabled: bool = False
    twin_port: int = Field(default=18801, ge=1024, le=65535, strict=True)
    token: str = Field(default="", max_length=128, repr=False)

    @model_validator(mode="after")
    def check(self) -> Self:
        ipaddress.ip_address(self.host)
        if self.tcp_port == self.twin_port:
            raise ValueError("上位机与数字孪生端口不能相同")
        if self.enabled and (
            len(self.token) < 32 or not self.token.isascii() or any(c.isspace() for c in self.token)
        ):
            raise ValueError("请设置 32～128 位无空白 ASCII 现场通信凭据")
        return self


class FieldCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: Literal[1]
    type: Literal["start", "status", "stop", "subscribe"]
    request_id: UUID
    diagnostic_id: UUID | None = None  # Reserved for platform-issued commissioning tasks.
    code: str = Field(default="", pattern=r"^[A-Za-z0-9_.-]{0,60}$")
    product_id: str = Field(default="", max_length=100)
    inspection_item: str = Field(default="", pattern=r"^[A-Za-z0-9_.-]{0,60}$")
    attributes: Attributes = Field(default_factory=dict)
    include_image: bool = Field(default=False, strict=True)

    @field_validator("version", mode="before")
    @classmethod
    def protocol_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("协议版本必须是整数")
        return value

    @model_validator(mode="after")
    def command(self) -> Self:
        if self.include_image and self.type not in {"status", "subscribe"}:
            raise ValueError("画面仅用于查询或订阅")
        if self.type == "start":
            if not self.code or not self.product_id or any(ord(c) < 32 for c in self.product_id):
                raise ValueError("启动指令需包含检测指令码和产品编号")
        elif self.code or self.product_id or self.inspection_item or self.attributes:
            raise ValueError("查询、订阅和停止只使用原启动请求编号")
        return self
