"""Verified directory snapshots and staged restore into empty service data directories."""

import os
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from filelock import FileLock, Timeout

from ..config import Deployment, Role
from .files import (
    copy_file,
    database_check,
    digest,
    is_sqlite,
    regular,
    require_space,
    snapshot_database,
)
from .models import (
    INCOMPLETE,
    MANIFEST,
    MAX_MANIFEST,
    FileEntry,
    MaintenanceError,
    Manifest,
    checked_path,
)


def absolute(path: Path) -> Path:
    # Inspect before resolve(), which would hide a junction at the supplied path.
    for parent in [path.absolute(), *path.absolute().parents]:
        if parent.is_symlink() or parent.is_junction():
            raise MaintenanceError("维护路径不能经过符号链接或目录联接。")
    return path.resolve()


def separate(config: Deployment, backup_root: Path) -> None:
    for node in config.nodes.values():
        root = node.data_dir.resolve()
        if (
            backup_root == root
            or backup_root.is_relative_to(root)
            or root.is_relative_to(backup_root)
        ):
            raise MaintenanceError("备份目录与服务数据目录不能相同或互相包含。")


@contextmanager
def stopped(config: Deployment, *, create: bool = False) -> Iterator[None]:
    with ExitStack() as locks:
        try:
            for node in sorted(config.nodes.values(), key=lambda item: str(item.data_dir)):
                root = absolute(node.data_dir)
                if create:
                    root.mkdir(parents=True, exist_ok=True, mode=0o700)
                if not root.is_dir():
                    raise MaintenanceError("部分本机服务尚无数据目录，请先确认配置和备份范围。")
                if (root / ".instance.lock").is_symlink():
                    raise MaintenanceError("服务锁文件不能是符号链接。")
                locks.enter_context(FileLock(root / ".instance.lock", timeout=0))
                if (root / INCOMPLETE).exists():
                    raise MaintenanceError(
                        "数据目录存在未完成恢复，请保留现场并选择新的空目录恢复。"
                    )
            yield
        except Timeout:
            raise MaintenanceError(
                "部分服务仍在运行或被其他维护操作占用；请先停止对应服务。"
            ) from None


def inventory(root: Path, *, skip_lock: bool = False) -> list[tuple[str, Path]]:
    result = []

    def unreadable(error: OSError) -> None:
        raise MaintenanceError("部分目录无法读取，不能生成或验证完整备份。") from error

    for current, directories, files in os.walk(root, followlinks=False, onerror=unreadable):
        for name in directories:
            checked_path(root, (Path(current) / name).relative_to(root).as_posix())
        for name in files:
            path = Path(current) / name
            if skip_lock and path == root / ".instance.lock":
                continue
            relative = path.relative_to(root).as_posix()
            checked_path(root, relative)
            regular(path)
            result.append((relative, path))
    return sorted(result)


def backup(config: Deployment, destination: Path) -> Manifest:
    destination = absolute(destination)
    separate(config, destination)
    if destination.exists():
        raise MaintenanceError("备份目标已存在，请使用新的目录名称，不会覆盖已有备份。")
    with stopped(config):
        inventories = {
            role: inventory(node.data_dir, skip_lock=True) for role, node in config.nodes.items()
        }
        require_space(
            destination,
            sum(path.stat().st_size for items in inventories.values() for _, path in items),
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        stage = destination.parent / f".{destination.name}.partial-{uuid4().hex}"
        stage.mkdir(mode=0o700)
        entries = []
        for role, items in inventories.items():
            databases = {relative for relative, path in items if is_sqlite(path)}
            sidecars = {name + suffix for name in databases for suffix in ("-wal", "-shm")}
            (stage / role).mkdir(mode=0o700)
            for relative, path in items:
                if relative in sidecars:
                    continue
                target = checked_path(stage / role, relative)
                database = relative in databases
                size, sha = snapshot_database(path, target) if database else copy_file(path, target)
                entries.append(
                    FileEntry(role=role, path=relative, size=size, sha256=sha, sqlite=database)
                )
        manifest = Manifest(
            created_at=datetime.now(UTC).isoformat(),
            services={role: node.service_id for role, node in config.nodes.items()},
            files=entries,
        )
        raw = manifest.model_dump_json(indent=2).encode()
        if len(raw) > MAX_MANIFEST:
            raise MaintenanceError("备份文件数量超出当前支持的清单大小。")
        with (stage / MANIFEST).open("xb") as stream:
            os.chmod(stage / MANIFEST, 0o600)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        verify(stage)
        # rename on Windows refuses an existing directory; explicitly check on POSIX too.
        if destination.exists():
            raise MaintenanceError("备份目标在操作期间被创建，请保留临时备份并换一个目标目录。")
        stage.rename(destination)
        return manifest


def verify(source: Path) -> Manifest:
    source = absolute(source)
    manifest_path = source / MANIFEST
    regular(manifest_path)
    if manifest_path.stat().st_size > MAX_MANIFEST:
        raise MaintenanceError("备份清单过大或损坏。")
    try:
        manifest = Manifest.model_validate_json(manifest_path.read_bytes())
    except ValueError:
        raise MaintenanceError("备份清单格式无效或文件路径冲突。") from None
    expected = {f"{item.role}/{item.path}" for item in manifest.files} | {MANIFEST}
    actual = {relative for relative, _ in inventory(source)}
    if actual != expected:
        raise MaintenanceError("备份文件缺失或存在清单外文件，完整性验证失败。")
    for entry in manifest.files:
        path = checked_path(source, f"{entry.role}/{entry.path}")
        if digest(path) != (entry.size, entry.sha256):
            raise MaintenanceError(f"备份内容校验失败（{entry.role}），请使用完整备份。")
        if entry.sqlite != is_sqlite(path):
            raise MaintenanceError("数据库文件类型与备份清单不符。")
        if entry.sqlite:
            database_check(path)
    return manifest


def plan_restore(config: Deployment, source: Path) -> Manifest:
    """Validate backup, ownership and empty targets without creating target directories."""
    source = absolute(source)
    separate(config, source)
    manifest = verify(source)
    identities = {role: node.service_id for role, node in config.nodes.items()}
    if identities != manifest.services:
        raise MaintenanceError(
            "备份服务范围或 service_id 与目标配置不同，请使用对应配置；不能克隆工位身份。"
        )
    # Validate every target before creating locks, staging or copying any content.
    for node in config.nodes.values():
        root = absolute(node.data_dir)
        if root.exists() and (
            not root.is_dir() or any(path.name != ".instance.lock" for path in root.iterdir())
        ):
            raise MaintenanceError(
                "恢复目标必须为空目录；已有数据不会被覆盖，请调整配置的数据目录。"
            )
    return manifest


def restore(config: Deployment, source: Path) -> Manifest:
    source = absolute(source)
    manifest = plan_restore(config, source)
    stages: dict[Role, Path] = {}
    with stopped(config, create=True):
        for node in config.nodes.values():
            if any(path.name != ".instance.lock" for path in node.data_dir.iterdir()):
                raise MaintenanceError("恢复目标在操作期间发生变化，已拒绝继续。")
            # During publication one staged file and its exclusive copy coexist.
            require_space(
                node.data_dir,
                sum(entry.size for entry in manifest.files)
                + max((entry.size for entry in manifest.files), default=0),
            )
        for role, node in config.nodes.items():
            with (node.data_dir / INCOMPLETE).open("x", encoding="utf-8") as marker:
                marker.write("恢复未完成；请勿启动或手动删除此标记。\n")
                marker.flush()
                os.fsync(marker.fileno())
            stage = node.data_dir / f".restore-stage-{uuid4().hex}"
            stage.mkdir(mode=0o700)
            stages[role] = stage
        for entry in manifest.files:
            original = checked_path(source, f"{entry.role}/{entry.path}")
            target = checked_path(stages[entry.role], entry.path)
            copy_file(original, target, (entry.size, entry.sha256))
            if entry.sqlite:
                database_check(target)
        # No live service can see partial data: all instance locks stay held and
        # the startup guard remains present until every service is published.
        for role, stage in stages.items():
            root = config.nodes[role].data_dir
            for relative, child in inventory(stage):
                destination = checked_path(root, relative)
                copy_file(child, destination, digest(child))
                child.unlink()
            for current, directories, _ in os.walk(stage, topdown=False):
                for name in directories:
                    (Path(current) / name).rmdir()
            stage.rmdir()
        for node in config.nodes.values():
            (node.data_dir / INCOMPLETE).unlink()
        return manifest
