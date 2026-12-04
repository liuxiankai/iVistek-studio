"""Health proves connectivity only; unfinished business capabilities are never advertised."""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import grpc
from filelock import FileLock
from ivistek_contracts.v1 import health_pb2 as messages
from ivistek_contracts.v1 import health_pb2_grpc as protocol
from ivistek_contracts.v1.storage_pb2_grpc import add_StorageServicer_to_server

from .config import Node, Role
from .rpc import OPTIONS, authenticate, bind
from .storage import Storage


class Health(protocol.HealthServicer):
    def __init__(self, role: Role, node: Node) -> None:
        self.role = role
        self.node = node
        self.token = node.endpoint.token()

    def Check(
        self, request: messages.HealthRequest, context: grpc.ServicerContext
    ) -> messages.HealthReply:
        authenticate(
            context, self.token, tuple(self.node.allowed_peers) if self.node.endpoint.tls else ()
        )
        if request.protocol_major != 1:
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, "protocol major mismatch")
        return messages.HealthReply(
            service_id=self.node.service_id,
            role=self.role,
            protocol_major=1,
            capabilities=["health.v1"],
        )


@contextmanager
def serve(
    role: Role, node: Node, register: Callable[[grpc.Server], None] | None = None
) -> Iterator[None]:
    node.data_dir.mkdir(parents=True, exist_ok=True)
    with FileLock(node.data_dir / ".instance.lock", timeout=0):
        if (node.data_dir / ".restore-incomplete").exists():
            raise RuntimeError("数据恢复尚未完成，禁止启动此目录；请检查维护结果。")
        handler = Health(role, node)
        # Platform permits at most eight long-lived video uploads; reserve workers
        # for heartbeat, commands, snapshots and detection frame delivery.
        workers = 16 if role == "platform" else 4
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix=role) as pool:
            server = grpc.server(pool, options=OPTIONS, maximum_concurrent_rpcs=workers * 2)
            protocol.add_HealthServicer_to_server(handler, server)
            add_StorageServicer_to_server(Storage(role, node), server)
            if register:
                register(server)
            try:
                bind(server, node)
                server.start()
                yield
            finally:
                server.stop(2).wait(4)
