"""Streaming copies and SQLite snapshots; never follow links or overwrite files."""

import hashlib
import os
import shutil
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from .models import MaintenanceError

CHUNK = 1024 * 1024


def regular(path: Path) -> None:
    if path.is_symlink() or path.is_junction() or not stat.S_ISREG(path.stat().st_mode):
        raise MaintenanceError("维护只支持普通文件，不支持链接或特殊设备文件。")


def digest(path: Path) -> tuple[int, str]:
    regular(path)
    sha, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK):
            size += len(chunk)
            sha.update(chunk)
    return size, sha.hexdigest()


def copy_file(
    source: Path, target: Path, expected: tuple[int, str] | None = None
) -> tuple[int, str]:
    regular(source)
    before = source.stat()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    sha, size = hashlib.sha256(), 0
    with source.open("rb") as original, target.open("xb") as output:
        os.chmod(target, 0o600)
        while chunk := original.read(CHUNK):
            size += len(chunk)
            sha.update(chunk)
            output.write(chunk)
        output.flush()
        os.fsync(output.fileno())
    after = source.stat()
    actual = (size, sha.hexdigest())
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or (
        expected is not None and actual != expected
    ):
        raise MaintenanceError("文件在复制期间变化或校验失败，操作未完成。")
    return actual


def is_sqlite(path: Path) -> bool:
    with path.open("rb") as stream:
        return stream.read(16) == b"SQLite format 3\x00" or path.suffix.lower() == ".sqlite3"


def database_check(path: Path) -> None:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        if (
            connection.execute("PRAGMA integrity_check").fetchone() != ("ok",)
            or connection.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise MaintenanceError("SQLite 完整性或外键检查失败，请保留原数据并排查。")
    except sqlite3.Error:
        raise MaintenanceError("数据库无法读取或校验，请确认服务已停止且数据库完整。") from None
    finally:
        connection.close()


def snapshot_database(source: Path, target: Path) -> tuple[int, str]:
    database_check(source)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with target.open("xb"):
        pass
    os.chmod(target, 0o600)
    with (
        closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        ) as original,
        closing(sqlite3.connect(target)) as output,
    ):
        original.backup(output)
        output.execute("PRAGMA journal_mode=DELETE")
    database_check(target)
    return digest(target)


def require_space(path: Path, needed: int) -> None:
    existing = path
    while not existing.exists():
        existing = existing.parent
    if shutil.disk_usage(existing).free < needed + 16 * 1024 * 1024:
        raise MaintenanceError("可用磁盘空间不足，请更换目录或释放空间后重试。")
