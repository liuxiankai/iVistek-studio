"""Bounded manifests and replayable deletion of caller-owned, fixed file selections."""

import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


def plain_path(path: Path) -> None:
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise OSError("存储路径包含链接，不能清理")


@dataclass
class Manifest:
    files: list[tuple[Path, int, int, int]]
    complete: bool
    fingerprint: str

    @property
    def size(self) -> int:
        return sum(entry[1] for entry in self.files)


def inspect_files(paths: list[Path], *, seconds: float = 3, limit: int = 50000) -> Manifest:
    files: list[tuple[Path, int, int, int]] = []
    pending = list(paths)
    started = time.monotonic()
    visited = 0
    complete = True
    try:
        while pending:
            if time.monotonic() - started > seconds or visited >= limit:
                complete = False
                break
            path = pending.pop()
            visited += 1
            plain_path(path)
            if not path.exists():
                continue
            if path.is_dir():
                with os.scandir(path) as entries:
                    for entry in entries:
                        if len(pending) + visited >= limit or time.monotonic() - started > seconds:
                            raise OSError("目录超过扫描限制")
                        pending.append(Path(entry.path))
            elif path.is_file():
                stat = path.stat()
                files.append((path, stat.st_size, stat.st_mtime_ns, stat.st_ino))
            else:
                raise OSError("不支持的文件类型")
    except OSError:
        complete = False
    files.sort(key=lambda entry: str(entry[0]))
    fingerprint = hashlib.sha256(
        json.dumps([(str(p), size, modified, inode) for p, size, modified, inode in files]).encode()
    ).hexdigest()
    return Manifest(files, complete, fingerprint)


def write_record(path: Path, record: dict[str, object]) -> None:
    plain_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    plain_path(temporary)
    temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def previous_result(path: Path, identity: str) -> dict[str, object] | None:
    plain_path(path)
    if not path.exists():
        return None
    record: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    if record["identity"] != identity:
        raise ValueError("相同清理请求不能更改资源或预览")
    if record["state"] == "running":
        return record | {
            "state": "interrupted",
            "reason": "上次清理中断，释放量可能少计；请刷新后重新选择",
        }
    return record


def remove_files(
    manifest: Manifest,
    journal: Path,
    identity: str,
    active: Callable[[], bool],
) -> dict[str, object]:
    record: dict[str, object] = {
        "identity": identity,
        "state": "running",
        "released_bytes": 0,
        "reason": "",
        "created_at": time.time(),
    }
    write_record(journal, record)
    released = 0
    try:
        for path, size, modified, inode in manifest.files:
            if not active():
                raise OSError("清理超时或连接中断，请刷新后重试")
            plain_path(path)
            stat = path.stat()
            if (stat.st_size, stat.st_mtime_ns, stat.st_ino) != (size, modified, inode):
                raise OSError("文件已变化，请刷新后重试")
            path.unlink()
            released += size
        record.update(state="completed", reason="已清理；需要时会重新生成或传输")
    except OSError:
        record.update(
            state="partial", reason="部分文件未清理，可能被占用、已变化或请求中断；请刷新后重试"
        )
    record["released_bytes"] = released
    write_record(journal, record)
    return record
