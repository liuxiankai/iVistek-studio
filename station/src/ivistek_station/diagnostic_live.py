"""Leased persistent test connection. Only this thread reads/writes its field socket."""

import json
import threading
import time
from concurrent.futures import Future
from typing import Any

from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.config import Node
from ivistek_runtime.diagnostics import MAX_LIVE_REPORT, LiveControl, LiveEvent, LiveReport
from ivistek_runtime.field import FieldCommand, FieldConfig

from .diagnostic_client import DiagnosticFailure, FieldClient, failure_code


class LiveCommissioning:
    def __init__(self, node: Node) -> None:
        self.node = node
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.report: LiveReport | None = None
        self.deadline = 0.0
        self.revision = 0
        self.pending: tuple[pb.DiagnosticTask, Future[dict[str, Any]]] | None = None
        self.sequence = 0

    def apply(self, raw: str, revision: int, config: str) -> None:
        control = LiveControl.model_validate_json(raw) if raw else None
        with self.lock:
            same = bool(
                control and self.report and control.connection_id == self.report.connection_id
            )
            if control and same and revision == self.revision and not self.stop.is_set():
                self.deadline = time.monotonic() + control.lease_seconds
                return
            # Never block the heartbeat on socket/TLS shutdown. A new connection waits
            # until the previous reader is gone, so it cannot mutate the new report.
            if self.thread and self.thread.is_alive():
                self.stop.set()
                return
        if not control or control.lease_seconds <= 0 or same:
            return
        with self.lock:
            self.stop = threading.Event()
            self.revision = revision
            self.deadline = time.monotonic() + control.lease_seconds
            self.sequence = 0
            self.report = LiveReport(
                connection_id=control.connection_id, transport=control.transport
            )
            self.thread = threading.Thread(
                target=self.run,
                args=(FieldConfig.model_validate_json(config),),
                daemon=True,
                name="station-live-commission",
            )
            self.thread.start()

    def event(self, direction: str, value: dict[str, Any]) -> None:
        assert self.report is not None
        self.sequence += 1
        payload = json.dumps(value, ensure_ascii=False)
        self.report.events.append(
            LiveEvent.model_validate(
                {
                    "sequence": self.sequence,
                    "at": time.time(),
                    "direction": direction,
                    "kind": value.get("type", "connection"),
                    "request_id": value.get("request_id", ""),
                    "payload": payload[:2048],
                    "truncated": len(payload) > 2048,
                }
            )
        )
        self.report.events = self.report.events[-40:]

    def json(self) -> str:
        with self.lock:
            if not self.report:
                return ""
            value = self.report.model_copy(deep=True)
            raw = value.model_dump_json()
            while len(raw.encode()) > MAX_LIVE_REPORT and value.events:
                value.events.pop(0)
                raw = value.model_dump_json()
            if len(raw.encode()) > MAX_LIVE_REPORT:
                value.reply_json = "{}"
                value.state, value.error_code = "error", "invalid_reply"
                raw = value.model_dump_json()
            return raw

    def execute(self, task: pb.DiagnosticTask) -> dict[str, Any]:
        future: Future[dict[str, Any]] = Future()
        with self.lock:
            if (
                not self.report
                or self.report.connection_id.hex != task.connection_id
                or self.report.state != "connected"
                or self.report.transport != task.transport
                or task.field_revision != self.revision
                or self.pending
                or self.stop.is_set()
                or time.monotonic() >= self.deadline
            ):
                raise DiagnosticFailure("unavailable")
            self.pending = (task, future)
        return future.result(timeout=10)

    def run(self, config: FieldConfig) -> None:
        assert self.report is not None
        client = FieldClient(self.node, config, self.report.transport)
        inflight: tuple[pb.DiagnosticTask, Future[dict[str, Any]]] | None = None
        waiting_until = 0.0
        try:
            ready = client.open()
            with self.lock:
                self.report.state = "connected"
                self.report.received = 1
                self.event("received", ready)
            while not self.stop.is_set() and time.monotonic() < self.deadline:
                with self.lock:
                    if not inflight and self.pending:
                        inflight, self.pending = self.pending, None
                if inflight and not waiting_until:
                    task, _ = inflight
                    if task.expires_at <= time.time():
                        raise DiagnosticFailure("expired")
                    command = FieldCommand.model_validate_json(task.command_json)
                    client.send(command)
                    with self.lock:
                        self.report.sent += 1
                        self.event(
                            "sent", command.model_dump(mode="json", exclude={"diagnostic_id"})
                        )
                    waiting_until = time.monotonic() + 6
                try:
                    value = client.receive(0.2)
                except TimeoutError:
                    if waiting_until and time.monotonic() >= waiting_until:
                        raise DiagnosticFailure("timeout") from None
                    continue
                with self.lock:
                    self.report.received += 1
                    self.event("received", value)
                    matches = bool(inflight and value.get("diagnostic_id") == inflight[0].id)
                    if matches:
                        assert inflight is not None
                        sent = FieldCommand.model_validate_json(inflight[0].command_json)
                        if (
                            value["type"] == "snapshot"
                            and value.get("request_id") != sent.request_id.hex
                        ):
                            raise DiagnosticFailure("invalid_reply")
                        if value["type"] == "snapshot" and sent.type in {"start", "subscribe"}:
                            self.report.request_id = sent.request_id.hex
                        inflight[1].set_result(value)
                        inflight, waiting_until = None, 0.0
                    if (
                        value["type"] == "snapshot"
                        and value.get("request_id") == self.report.request_id
                    ):
                        self.report.last_received_at = time.time()
                        self.report.reply_json = json.dumps(value, ensure_ascii=False)
            with self.lock:
                self.report.state = "disconnected"
                self.event("system", {"type": "disconnected"})
        except Exception as cause:
            with self.lock:
                self.report.state = "error"
                self.report.error_code = failure_code(cause)
                self.event("system", {"type": "error", "message": self.report.error_code})
        finally:
            try:
                client.close()
            finally:
                with self.lock:
                    for item in (inflight, self.pending):
                        if item and not item[1].done():
                            item[1].set_exception(DiagnosticFailure("unavailable"))
                    self.pending = None

    def close(self) -> None:
        self.stop.set()
        thread = self.thread
        if thread:
            thread.join(timeout=12)
        self.thread = None
