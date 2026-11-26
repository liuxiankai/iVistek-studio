"""Commission through the real local field listeners without importing platform logic."""

import json
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.config import Node
from ivistek_runtime.field import FieldCommand, FieldConfig

from .diagnostic_client import DiagnosticFailure, FieldClient, failure_code
from .diagnostic_live import LiveCommissioning


class Commissioning:
    def __init__(self, node: Node) -> None:
        self.node = node
        self.live = LiveCommissioning(node)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="station-commission")
        self.lock = threading.Lock()
        self.future: Future[pb.DiagnosticReport] | None = None
        self.active = ""
        self.completed: OrderedDict[str, pb.DiagnosticReport] = OrderedDict()
        self.closed = False

    def report(self) -> pb.DiagnosticReport | None:
        with self.lock:
            if self.future and self.future.done():
                result = self.future.result()
                self.completed[self.active] = result
                self.future = None
                while len(self.completed) > 100:
                    self.completed.popitem(last=False)
            return self.completed.get(self.active)

    def apply(self, task: pb.DiagnosticTask, revision: int, raw: str) -> None:
        self.report()
        with self.lock:
            if self.closed or not task.id or self.future:
                return
            self.active = task.id
            if task.id in self.completed:
                return
            frozen = pb.DiagnosticTask()
            frozen.CopyFrom(task)
            self.future = self.pool.submit(self.execute, frozen, revision, raw)

    def close(self) -> None:
        with self.lock:
            self.closed = True
        self.live.close()
        self.pool.shutdown(wait=True, cancel_futures=True)

    def execute(self, task: pb.DiagnosticTask, revision: int, raw: str) -> pb.DiagnosticReport:
        started = time.monotonic()
        error, reply = "", {}
        client = None
        try:
            if task.expires_at <= time.time():
                raise DiagnosticFailure("expired")
            if task.field_revision != revision:
                raise DiagnosticFailure("changed")
            command = FieldCommand.model_validate_json(task.command_json)
            if (
                command.diagnostic_id is None
                or command.diagnostic_id.hex != task.id
                or task.transport not in {"controller", "twin"}
            ):
                raise DiagnosticFailure("invalid_reply")
            if task.connection_id:
                reply = self.live.execute(task)
            else:
                client = FieldClient(
                    self.node, FieldConfig.model_validate_json(raw), task.transport
                )
                client.open()
                client.send(command)
                reply = client.receive(6)
            if reply.get("type") not in {"snapshot", "error"} or (
                reply["type"] == "snapshot" and reply.get("request_id") != command.request_id.hex
            ):
                raise DiagnosticFailure("invalid_reply")
        except Exception as cause:
            error = failure_code(cause)
        finally:
            if client:
                client.close()
        return pb.DiagnosticReport(
            id=task.id,
            error_code=error,
            reply_json=json.dumps(reply if not error else {}, ensure_ascii=False),
            elapsed_ms=(time.monotonic() - started) * 1000,
        )
