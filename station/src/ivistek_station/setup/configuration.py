"""Validated connection settings and conflict-safe configuration persistence."""

import hashlib
import json
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path

from filelock import FileLock
from ivistek_runtime.config import TLS, Config, Deployment, Endpoint, Node, Remote, load
from pydantic import Field


class SetupError(ValueError):
    """An actionable message safe to show without connection secrets."""


class Settings(Config):
    station_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    data_dir: str = Field(min_length=1, max_length=2048)
    local_address: str = Field(min_length=1, max_length=300)
    platform_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,80}$")
    platform_address: str = Field(min_length=1, max_length=300)
    tls: bool = False
    ca: str = Field(default="", max_length=2048)
    certificate: str = Field(default="", max_length=2048)
    key: str = Field(default="", max_length=2048)


def defaults(path: Path) -> Deployment:
    return Deployment(
        nodes={
            "station": Node(
                service_id="station-local",
                data_dir=(path.parent / "../station/var/station").resolve(),
                endpoint=Endpoint(address="127.0.0.1:45104"),
            )
        },
        remotes={
            "platform": Remote(
                service_id="platform-local", endpoint=Endpoint(address="127.0.0.1:45101")
            )
        },
    )


def read(path: Path) -> Deployment:
    config = load(path) if path.exists() else defaults(path)
    if set(config.nodes) != {"station"} or set(config.remotes) != {"platform"}:
        raise SetupError("设置页仅支持独立工位配置，请选择工位端配置文件。")
    return config


def revision(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "new"


def settings(config: Deployment) -> Settings:
    node, remote = config.nodes["station"], config.remotes["platform"]
    tls = remote.endpoint.tls
    return Settings(
        station_id=node.service_id,
        data_dir=str(node.data_dir),
        local_address=node.endpoint.address,
        platform_id=remote.service_id,
        platform_address=remote.endpoint.address,
        tls=tls is not None,
        ca=str(tls.ca) if tls else "",
        certificate=str(tls.certificate) if tls else "",
        key=str(tls.key) if tls else "",
    )


def build(base: Deployment, values: Settings) -> Deployment:
    if not Path(values.data_dir).is_absolute():
        raise SetupError("数据目录请填写工位电脑上的完整路径。")
    payload = base.model_dump()
    node = payload["nodes"]["station"]
    node["service_id"], node["data_dir"] = values.station_id, str(Path(values.data_dir).resolve())
    node["endpoint"]["address"] = values.local_address
    remote = payload["remotes"]["platform"]
    remote["service_id"] = values.platform_id
    remote["endpoint"]["address"] = values.platform_address
    tls = None
    if values.tls:
        paths = [values.ca, values.certificate, values.key]
        if any(not value or not Path(value).is_absolute() for value in paths):
            raise SetupError("请填写 CA、工位证书和私钥在工位电脑上的完整路径。")
        tls = TLS(ca=Path(values.ca), certificate=Path(values.certificate), key=Path(values.key))
    remote["endpoint"]["tls"] = tls.model_dump() if tls else None
    result = Deployment.model_validate(payload)
    old, new = base.nodes["station"], result.nodes["station"]
    if (old.data_dir / "registration.key").exists() and (
        old.service_id != new.service_id or old.data_dir != new.data_dir
    ):
        raise SetupError(
            "此工位已有注册身份，不能通过接入向导更改编号或数据目录。新工位请使用独立配置。"
        )
    return result


def encode(config: Deployment) -> str:
    def quoted(value: object) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = []
    for prefix, target in (
        ("nodes.station", config.nodes["station"]),
        ("remotes.platform", config.remotes["platform"]),
    ):
        lines.extend([f"[{prefix}]", f"service_id = {quoted(target.service_id)}"])
        if isinstance(target, Node):
            lines.append(f"data_dir = {quoted(str(target.data_dir))}")
            if target.bind is not None:
                lines.append(f"bind = {quoted(target.bind)}")
            if target.allowed_peers:
                lines.append(f"allowed_peers = {quoted(target.allowed_peers)}")
        endpoint = target.endpoint
        lines.extend(
            [
                f"[{prefix}.endpoint]",
                f"address = {quoted(endpoint.address)}",
                f"token_env = {quoted(endpoint.token_env)}",
            ]
        )
        if tls := endpoint.tls:
            lines.append(f"[{prefix}.endpoint.tls]")
            lines.extend(
                f"{name} = {quoted(str(value))}" for name, value in tls.model_dump().items()
            )
        lines.append("")
    return "\n".join(lines)


def save(path: Path, config: Deployment, expected: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".setup.lock", timeout=0):
        if revision(path) != expected:
            raise SetupError("配置文件已被其他程序修改，请重新打开设置页后再保存。")
        # Recheck identity under the write lock, including an identity created since page load.
        build(read(path), settings(config))
        roots = {config.nodes["station"].data_dir, read(path).nodes["station"].data_dir}
        with ExitStack() as stack:
            for root in sorted(roots):
                root.mkdir(parents=True, exist_ok=True)
                stack.enter_context(FileLock(root / ".instance.lock", timeout=0))
            descriptor, name = tempfile.mkstemp(prefix=".station-", suffix=".tmp", dir=path.parent)
            temporary = Path(name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as output:
                    output.write(encode(config))
                    output.flush()
                    os.fsync(output.fileno())
                load(temporary)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
    return revision(path)
