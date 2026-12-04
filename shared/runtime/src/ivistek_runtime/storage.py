"""Bounded local disk inventory, exposed through the authenticated service endpoint."""

import os
import shutil
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import grpc
from ivistek_contracts.v1 import storage_pb2 as messages
from ivistek_contracts.v1 import storage_pb2_grpc as protocol

from .config import Node, Role
from .rpc import authenticate


def inventory(root: Path, *, limit: int = 100_000, seconds: float = 5) -> messages.StorageReply:
    reply = messages.StorageReply(
        data_directory=str(root), complete=True, measured_at=datetime.now(UTC).isoformat()
    )
    started = time.monotonic()
    if root.is_symlink() or root.is_junction():
        raise OSError("Storage root must not be a link")
    reply.disk_free_bytes = shutil.disk_usage(root).free
    pending = [root]
    buckets: dict[str, list[int]] = {}
    visited = 0
    while pending:
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    visited += 1
                    if visited > limit or time.monotonic() - started > seconds:
                        reply.complete = False
                        pending.clear()
                        break
                    path = Path(entry.path)
                    try:
                        if entry.is_symlink() or path.is_junction():
                            reply.skipped += 1
                            reply.complete = False
                        elif entry.is_dir(follow_symlinks=False):
                            pending.append(path)
                        elif entry.is_file(follow_symlinks=False):
                            parts = path.relative_to(root).parts
                            key = (
                                "/".join(parts[: min(2, len(parts) - 1)])
                                if len(parts) > 1
                                else "[root]"
                            )
                            if key not in buckets and len(buckets) >= 128:
                                key = "[other]"
                            bucket = buckets.setdefault(key, [0, 0])
                            size = entry.stat(follow_symlinks=False).st_size
                            bucket[0] += 1
                            bucket[1] += size
                            reply.total_bytes += size
                    except OSError:
                        reply.skipped += 1
                        reply.complete = False
        except OSError:
            reply.skipped += 1
            reply.complete = False
    reply.buckets.extend(
        messages.StorageBucket(path=key, files=value[0], bytes=value[1])
        for key, value in sorted(buckets.items())
    )
    return reply


class Storage(protocol.StorageServicer):
    def __init__(self, role: Role, node: Node) -> None:
        self.role, self.node = role, node
        self.lock = threading.Lock()
        self.cached: messages.StorageReply | None = None
        self.checked = 0.0

    def Inspect(
        self, request: messages.StorageRequest, context: grpc.ServicerContext
    ) -> messages.StorageReply:
        authenticate(
            context,
            self.node.endpoint.token(),
            tuple(self.node.allowed_peers) if self.node.endpoint.tls else (),
        )
        with self.lock:
            if self.cached is not None and time.monotonic() - self.checked < 30:
                return self.cached
            try:
                reply = inventory(self.node.data_dir)
            except OSError:
                context.abort(grpc.StatusCode.UNAVAILABLE, "Storage inventory unavailable")
            reply.service_id = self.node.service_id
            reply.role = self.role
            self.cached, self.checked = reply, time.monotonic()
            return reply
