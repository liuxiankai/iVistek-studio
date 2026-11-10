"""Installation metadata stays separate from service data and immutable releases."""

import json
import os
import re
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from ..config import Deployment, load
from ..maintenance.backup import absolute
from ..maintenance.models import MaintenanceError


class Installation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal[1] = 1
    side: Literal["server", "station"]
    active: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
    config: str
    previous: str | None = None
    previous_config: str | None = None
    snapshot: str | None = None
    engine: bool = False


def release_name(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", value):
        raise MaintenanceError("版本名称只能使用字母、数字、点、下划线和横线，最长 80 位。")
    return value


def read(root: Path) -> Installation:
    root = absolute(root)
    state = Installation.model_validate_json((root / "installation.json").read_bytes())
    release_name(state.active)
    for value in (state.config, state.previous_config, state.snapshot):
        if value is not None and (Path(value).is_absolute() or ".." in Path(value).parts):
            raise MaintenanceError("安装状态中的路径无效。")
    if state.previous is not None:
        release_name(state.previous)
    return state


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        os.chmod(temporary, 0o600)
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def save(root: Path, state: Installation) -> None:
    write_json(root / "installation.json", state.model_dump())


def deployment(root: Path, state: Installation) -> Deployment:
    config = load(root / state.config)
    roles = set(config.nodes)
    if (state.side == "server" and ("station" in roles or "platform" not in roles)) or (
        state.side == "station" and roles != {"station"}
    ):
        raise MaintenanceError("安装端与本机服务配置不一致。")
    return config


def python(root: Path, state: Installation, release: str | None = None) -> Path:
    return (
        root
        / "releases"
        / release_name(release or state.active)
        / state.side
        / ".venv"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )


def environment(root: Path, config: Deployment) -> dict[str, str]:
    path = root / "credentials.json"
    if os.name != "nt" and path.stat().st_mode & 0o077:
        raise MaintenanceError("凭据文件权限过宽，请设置为仅安装账户可读写。")
    values = json.loads(path.read_text(encoding="utf-8"))
    names = {target.endpoint.token_env for target in config.targets().values()}
    if (
        not isinstance(values, dict)
        or set(values) != names
        or not all(
            isinstance(value, str)
            and 32 <= len(value) <= 512
            and value.isascii()
            and not any(char.isspace() for char in value)
            for value in values.values()
        )
    ):
        raise MaintenanceError("安装凭据与配置不匹配，请检查 credentials.json。")
    # Explicitly remove inherited development overrides.
    result = {
        key: value
        for key, value in os.environ.items()
        if key not in {"IVISTEK_STOP_FILE", "IVISTEK_WEB_DIR", "PYTHONPATH", "PYTHONHOME"}
    }
    return {**result, **values, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
