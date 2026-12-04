"""Serialized install/upgrade/rollback with recoverable database migrations."""

import json
import os
import secrets
from pathlib import Path
from typing import Literal
from uuid import uuid4

from filelock import FileLock

from ..config import load
from ..maintenance import backup, restore
from ..maintenance.backup import absolute
from ..maintenance.models import MaintenanceError
from . import releases, supervisor
from .state import Installation, deployment, read, save, write_json


def install(
    source: Path,
    root: Path,
    side: Literal["server", "station"],
    version: str,
    config_path: Path,
    *,
    engine: bool = False,
    prebuilt_web: bool = False,
) -> Installation:
    root = absolute(root)
    if root.exists():
        raise MaintenanceError("安装目标已存在，请指定新的空位置。")
    if side == "station" and engine:
        raise MaintenanceError("工位不安装模型引擎。")
    if side == "station" and prebuilt_web:
        raise MaintenanceError("预构建网页仅用于服务端。")
    config = load(config_path)
    if (side == "server" and ("platform" not in config.nodes or "station" in config.nodes)) or (
        side == "station" and set(config.nodes) != {"station"}
    ):
        raise MaintenanceError("安装配置不属于所选端。")
    names = {node.endpoint.token_env for node in config.targets().values()}
    values = {}
    for name in names:
        value = os.environ.get(name)
        if value is None and side == "server" and not config.remotes:
            value = secrets.token_urlsafe(48)
        if (
            value is None
            or not 32 <= len(value) <= 512
            or not value.isascii()
            or any(c.isspace() for c in value)
        ):
            raise MaintenanceError("安装前请设置与其他端一致的服务凭据环境变量。")
        values[name] = value
    # The configuration is a template; existing development data is never migrated implicitly.
    for role, node in config.nodes.items():
        node.data_dir = root / "data" / role
    root.mkdir(parents=True, mode=0o700)
    (root / "control").mkdir(mode=0o700)
    with FileLock(root / "control/operation.lock", timeout=0):
        (root / "control/maintenance").touch()
        write_json(root / "credentials.json", values)
        state = Installation(side=side, active=version, config="config/initial.toml", engine=engine)
        releases.write_config(root / state.config, config)
        releases.prepare(source, root, side, version, engine, prebuilt_web)
        supervisor.run(root, state, smoke=True)
        save(root, state)
        (root / "control/maintenance").unlink()
        return state


def _restore_state(
    root: Path, before: Installation, snapshot: str, *, clear_history: bool = False
) -> Installation:
    config = deployment(root, before)
    identifier = uuid4().hex
    for role, node in config.nodes.items():
        node.data_dir = root / "data" / f"recovery-{identifier}" / role
    restored = before.model_copy(
        update={
            "config": f"config/recovery-{identifier}.toml",
            "previous": None if clear_history else before.previous,
            "previous_config": None if clear_history else before.previous_config,
            "snapshot": None if clear_history else before.snapshot,
        }
    )
    releases.write_config(root / restored.config, config)
    restore(config, root / snapshot)
    supervisor.run(root, restored, smoke=True)
    save(root, restored)
    return restored


def recover(root: Path) -> Installation:
    """Call only while holding operation.lock. A crash never guesses migration compatibility."""
    pending = root / "control/pending.json"
    if pending.exists():
        record = json.loads(pending.read_text(encoding="utf-8"))
        before = Installation.model_validate(record["before"])
        snapshot = record["snapshot"]
        if (
            not isinstance(snapshot, str)
            or Path(snapshot).is_absolute()
            or ".." in Path(snapshot).parts
        ):
            raise MaintenanceError("维护记录路径无效。")
        restored = _restore_state(root, before, snapshot)
        pending.unlink()
    else:
        restored = read(root)
    (root / "control/maintenance").unlink(missing_ok=True)
    return restored


def upgrade(source: Path, root: Path, version: str, *, prebuilt_web: bool = False) -> Installation:
    root = absolute(root)
    with FileLock(root / "control/operation.lock", timeout=0):
        before = read(root)
        if (root / "control/maintenance").exists():
            raise MaintenanceError("上次维护未完成，请先执行 recover。")
        # Build while the existing release is still usable. Failure does not stop it.
        releases.prepare(source, root, before.side, version, before.engine, prebuilt_web)
        (root / "control/maintenance").touch()
        supervisor.request_stop(root)
        snapshot = f"backups/pre-upgrade-{uuid4().hex}"
        backup(deployment(root, before), root / snapshot)
        write_json(
            root / "control/pending.json", {"before": before.model_dump(), "snapshot": snapshot}
        )
        candidate = before.model_copy(
            update={
                "active": version,
                "previous": before.active,
                "previous_config": before.config,
                "snapshot": snapshot,
            }
        )
        try:
            supervisor.run(root, candidate, smoke=True)
            save(root, candidate)
        except Exception:
            recover(root)
            raise MaintenanceError(
                "新版本验收失败，已恢复升级前的程序与数据；请检查日志。"
            ) from None
        (root / "control/pending.json").unlink()
        (root / "control/maintenance").unlink()
        return candidate


def rollback(root: Path) -> Installation:
    root = absolute(root)
    with FileLock(root / "control/operation.lock", timeout=0):
        current = read(root)
        if (root / "control/maintenance").exists():
            raise MaintenanceError("上次维护未完成，请先执行 recover。")
        if not current.previous or not current.previous_config or not current.snapshot:
            raise MaintenanceError("没有可回滚的上一个版本及对应备份。")
        (root / "control/maintenance").touch()
        supervisor.request_stop(root)
        preservation = f"backups/pre-rollback-{uuid4().hex}"
        backup(deployment(root, current), root / preservation)
        write_json(
            root / "control/pending.json",
            {"before": current.model_dump(), "snapshot": preservation},
        )
        previous = current.model_copy(
            update={"active": current.previous, "config": current.previous_config}
        )
        try:
            result = _restore_state(root, previous, current.snapshot, clear_history=True)
        except Exception:
            recover(root)
            raise MaintenanceError("回滚验收失败，已恢复回滚前的版本与数据；请检查日志。") from None
        (root / "control/pending.json").unlink()
        (root / "control/maintenance").unlink()
        return result
