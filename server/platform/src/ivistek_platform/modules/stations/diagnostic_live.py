"""Ephemeral commissioning leases; never used as the source of detection results."""

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from ivistek_runtime.diagnostics import DIAGNOSTIC_ERRORS, MAX_LIVE_REPORT, LiveControl, LiveReport
from pydantic import ValidationError

from ..projects.models import BusinessError, Input


class LiveInput(Input):
    connection_id: UUID
    action: Literal["connect", "renew", "disconnect"]
    transport: Literal["controller", "twin"] = "controller"


@dataclass
class Lease:
    control: LiveControl
    boot_id: str
    station_revision: int
    field_revision: int
    deadline: float
    report: LiveReport
    reported_at: float = 0


class LiveDiagnostics:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.leases: dict[str, Lease] = {}

    def current(self, station: sqlite3.Row) -> Lease | None:
        entry = self.leases.get(station["id"])
        if entry and (
            time.monotonic() >= entry.deadline
            or entry.boot_id != station["boot_id"]
            or entry.station_revision != station["revision"]
            or entry.field_revision != station["field_revision"]
            or not station["enabled"]
            or time.time() - station["last_seen"] >= 12
        ):
            entry.deadline = 0
            entry.report.state = "disconnected"
        return entry

    def control(self, station: sqlite3.Row, values: LiveInput) -> dict[str, object]:
        with self.lock:
            entry = self.current(station)
            same = bool(entry and entry.control.connection_id == values.connection_id)
            if values.action == "disconnect":
                if same:
                    assert entry is not None
                    entry.deadline = 0
                    entry.report.state = "disconnected"
                return self.snapshot(station)
            if entry and entry.deadline > time.monotonic() and not same:
                raise BusinessError(409, "另一个联调窗口正在使用此工位，请先断开原连接")
            if values.action == "renew" and (
                not same or not entry or entry.deadline <= time.monotonic()
            ):
                raise BusinessError(409, "联调连接已结束，请重新连接；检测任务不受影响")
            if same:
                assert entry is not None
                if entry.control.transport != values.transport:
                    raise BusinessError(409, "切换通信通道前请先断开连接")
                if entry.deadline <= time.monotonic():
                    raise BusinessError(409, "旧联调连接已结束，请使用新的连接编号")
                entry.deadline = time.monotonic() + 15
            else:
                control = LiveControl(
                    connection_id=values.connection_id, transport=values.transport, lease_seconds=5
                )
                self.leases[station["id"]] = Lease(
                    control,
                    station["boot_id"],
                    station["revision"],
                    station["field_revision"],
                    time.monotonic() + 15,
                    LiveReport(connection_id=values.connection_id, transport=values.transport),
                )
            return self.snapshot(station)

    def require(self, station: sqlite3.Row, identifier: UUID, transport: str) -> None:
        with self.lock:
            entry = self.current(station)
            if (
                not entry
                or entry.deadline <= time.monotonic()
                or entry.control.connection_id != identifier
                or entry.control.transport != transport
                or entry.report.state != "connected"
                or time.time() - entry.reported_at > 6
            ):
                raise BusinessError(409, "请先建立对应通道的联调连接，再发送指令")

    def exchange(self, station: sqlite3.Row, raw: str) -> str:
        if len(raw.encode()) > MAX_LIVE_REPORT:
            raise BusinessError(422, "联调连接报告过大")
        try:
            report = LiveReport.model_validate_json(raw) if raw else None
            if report:
                reply = json.loads(report.reply_json)
                if not isinstance(reply, dict) or report.error_code not in DIAGNOSTIC_ERRORS:
                    raise ValueError()
                if reply and (
                    reply.get("type") != "snapshot"
                    or reply.get("station_id") != station["id"]
                    or reply.get("request_id") != report.request_id
                ):
                    raise ValueError()
        except (ValueError, ValidationError):
            raise BusinessError(422, "联调连接报告无效") from None
        with self.lock:
            entry = self.current(station)
            if not entry or entry.deadline <= time.monotonic():
                return ""
            if report and report.connection_id == entry.control.connection_id:
                if report.transport != entry.control.transport:
                    raise BusinessError(422, "联调连接通道不匹配")
                entry.report = report
                entry.reported_at = time.time()
            # Station must also stop when platform heartbeats disappear.
            return entry.control.model_copy(
                update={"lease_seconds": min(5, entry.deadline - time.monotonic())}
            ).model_dump_json()

    def snapshot(self, station: sqlite3.Row) -> dict[str, object]:
        with self.lock:
            entry = self.current(station)
            if not entry:
                return {"state": "disconnected"}
            result = entry.report.model_dump(mode="json", exclude={"reply_json"})
            fresh = bool(entry.reported_at and time.time() - entry.reported_at <= 6)
            result.update(
                error=DIAGNOSTIC_ERRORS.get(entry.report.error_code, "联调连接异常"),
                fresh=fresh and entry.report.state == "connected",
                reported_at=entry.reported_at,
                reply=json.loads(entry.report.reply_json),
            )
            return result
