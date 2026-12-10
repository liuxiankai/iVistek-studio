"""Validated deployment data. Remote references never carry another machine's paths."""

from __future__ import annotations

import ipaddress
import os
import re
import tomllib
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["platform", "trainer", "inference"]


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")


def is_loopback(address: str) -> bool:
    pattern = r"\[([^\]]+)\]:(\d+)" if address.startswith("[") else r"([^:/\s]+):(\d+)"
    match = re.fullmatch(pattern, address)
    if not match or not 1 <= int(match[2]) <= 65535:
        raise ValueError("地址须为 host:port 或 [IPv6]:port")
    try:
        return ipaddress.ip_address(match[1]).is_loopback
    except ValueError:
        return False


class TLS(Config):
    ca: Path
    certificate: Path
    key: Path = Field(repr=False)


class Endpoint(Config):
    address: str
    token_env: str = Field(default="IVISTEK_RPC_TOKEN", pattern=r"^[A-Z][A-Z0-9_]{0,79}$")
    tls: TLS | None = None

    @model_validator(mode="after")
    def require_secure_remote(self) -> Self:
        if not is_loopback(self.address) and self.tls is None:
            raise ValueError("跨机器 RPC 必须配置双向 TLS")
        return self

    def token(self) -> str:
        value = os.environ.get(self.token_env, "")
        if not 32 <= len(value) <= 512 or not value.isascii() or any(c.isspace() for c in value):
            raise ValueError(f"请设置 {self.token_env}：32～512 位无空白 ASCII 凭据")
        return value


class Remote(Config):
    service_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    endpoint: Endpoint


class Node(Remote):
    data_dir: Path
    bind: str | None = None
    allowed_peers: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_listener(self) -> Self:
        if self.bind and not is_loopback(self.bind) and self.endpoint.tls is None:
            raise ValueError("非回环监听必须启用 TLS")
        if self.endpoint.tls and (
            not self.allowed_peers or any(not p.strip() for p in self.allowed_peers)
        ):
            raise ValueError("TLS 监听必须指定允许的证书身份")
        return self


class Web(Config):
    host: Literal["127.0.0.1", "::1"] = "127.0.0.1"
    port: int = Field(default=8100, ge=1024, le=65535)
    # Retained for existing configuration files. Every platform requires login.
    team_access: bool = Field(default=True, exclude=True)
    public_origin: str | None = None

    @model_validator(mode="after")
    def check_public_origin(self) -> Self:
        if self.public_origin is not None:
            url = urlsplit(self.public_origin)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.password is not None
                or url.path
                or url.query
                or url.fragment
                or self.public_origin != f"https://{url.netloc.lower()}"
                or url.port == 0
            ):
                raise ValueError("公开网页须填写完整 HTTPS 来源，例如 https://studio.example.com")
        return self


class Deployment(Config):
    nodes: dict[Role, Node]
    remotes: dict[Role, Remote] = Field(default_factory=dict)
    device_inference: dict[str, Endpoint] = Field(default_factory=dict)
    web: Web = Field(default_factory=Web)

    def targets(self) -> dict[Role, Remote]:
        return {**self.remotes, **self.nodes}

    @model_validator(mode="after")
    def check_ownership(self) -> Self:
        if not self.nodes:
            raise ValueError("至少需要一个本机服务")
        if any(not re.fullmatch(r"[0-9a-f]{32}", key) for key in self.device_inference):
            raise ValueError("设备推理连接须使用平台登记的设备 ID")
        if self.nodes.keys() & self.remotes.keys():
            raise ValueError("同一服务不能同时声明为本机服务和外部连接")
        targets_by_role = self.targets()
        if "platform" in self.nodes and not {"trainer", "inference"} <= targets_by_role.keys():
            raise ValueError("平台需要训练和推理服务的本机配置或外部连接")
        targets = list(targets_by_role.values())
        if len({n.service_id for n in targets}) != len(targets) or len(
            {n.endpoint.address for n in targets}
        ) != len(targets):
            raise ValueError("服务身份和地址必须唯一")
        roots = [n.data_dir.resolve() for n in self.nodes.values()]
        if any(
            a == b or a in b.parents or b in a.parents
            for i, a in enumerate(roots)
            for b in roots[i + 1 :]
        ):
            raise ValueError("服务数据目录必须独立")
        return self


def load(path: Path) -> Deployment:
    path = path.resolve()
    result = Deployment.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    for node in result.nodes.values():
        node.data_dir = (path.parent / node.data_dir).resolve()
    endpoints = [t.endpoint for t in result.targets().values()] + list(
        result.device_inference.values()
    )
    for endpoint in endpoints:
        if tls := endpoint.tls:
            tls.ca = (path.parent / tls.ca).resolve()
            tls.certificate = (path.parent / tls.certificate).resolve()
            tls.key = (path.parent / tls.key).resolve()
    return Deployment.model_validate(result.model_dump())


def compose(configs: list[Deployment]) -> Deployment:
    """Compose launch inputs without changing service ownership or storage locations."""
    nodes: dict[Role, Node] = {}
    remotes: dict[Role, Remote] = {}
    web = Web()
    device_inference: dict[str, Endpoint] = {}
    for config in configs:
        for role, node in config.nodes.items():
            if role in nodes:
                raise ValueError("重复声明本机服务")
            nodes[role] = node
        for role, remote in config.remotes.items():
            previous = remotes.get(role)
            if previous and previous != remote:
                raise ValueError("多个配置中的外部连接不一致")
            remotes[role] = remote
        if "platform" in config.nodes:
            web = config.web
            device_inference = config.device_inference
    for role in nodes.keys() & remotes.keys():
        node, remote = nodes[role], remotes.pop(role)
        if (node.service_id, node.endpoint.address, node.endpoint.token_env) != (
            remote.service_id,
            remote.endpoint.address,
            remote.endpoint.token_env,
        ):
            raise ValueError("外部连接与同时启动的本机服务不匹配")
    return Deployment(nodes=nodes, remotes=remotes, web=web, device_inference=device_inference)
