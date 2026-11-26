"""Same-account local discovery. Secrets remain OS-protected and never reach the browser."""

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .config import Node, Remote, is_loopback
from .maintenance.models import MaintenanceError
from .native_credentials import read_credentials, save_credentials


def directory() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share")))
    return base / "iVistek/local-connections"


@contextmanager
def publish(node: Node) -> Iterator[None]:
    if node.endpoint.tls or not is_loopback(node.endpoint.address):
        yield
        return
    path = directory() / f"{uuid4().hex}.json"
    metadata = json.dumps({"id": node.service_id, "address": node.endpoint.address})
    try:
        save_credentials(path, {metadata: node.endpoint.token()})
    except (OSError, MaintenanceError):
        # Discovery is optional; failure must not stop an otherwise healthy platform.
        yield
        return
    try:
        yield
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def find(remote: Remote) -> str:
    if remote.endpoint.tls or not is_loopback(remote.endpoint.address):
        raise MaintenanceError("自动连接仅适用于本机平台；跨电脑请使用配对码。")
    matches: set[str] = set()
    for index, path in enumerate(directory().glob("*.json")):
        if index >= 128:
            break
        try:
            for key, token in read_credentials(path).items():
                metadata = json.loads(key)
                if metadata == {"id": remote.service_id, "address": remote.endpoint.address}:
                    matches.add(token)
        except (OSError, ValueError, MaintenanceError):
            continue
    if len(matches) != 1:
        raise MaintenanceError("未找到唯一的本机平台。请先启动新版服务端，或在平台生成配对码。")
    return matches.pop()
