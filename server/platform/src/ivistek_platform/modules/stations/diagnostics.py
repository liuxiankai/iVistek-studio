"""Durable, expiring commissioning tasks delivered over the station's existing RPC channel."""

import hashlib
import json
import sqlite3
import time
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.diagnostics import DIAGNOSTIC_ERRORS, FieldMetrics
from ivistek_runtime.field import MAX_REPLY, FieldCommand, FieldConfig
from pydantic import model_validator

from ..detection.judgment import judgment
from ..projects.models import BusinessError, Input
from .diagnostic_live import LiveDiagnostics, LiveInput
from .models import ERRORS, FIELD_ERRORS

if TYPE_CHECKING:
    from .service import Stations


class DiagnosticInput(Input):
    request_id: UUID
    transport: Literal["controller", "twin"] = "controller"
    command: FieldCommand
    connection_id: UUID | None = None

    @model_validator(mode="after")
    def command_scope(self) -> "DiagnosticInput":
        if self.command.diagnostic_id is not None:
            raise ValueError("联调标识由平台分配")
        if self.transport == "twin" and self.command.type not in {"status", "subscribe"}:
            raise ValueError("数字孪生只支持查询和订阅")
        if self.command.include_image and self.transport != "twin":
            raise ValueError("画面检查需使用数字孪生连接")
        return self


def summary(row: sqlite3.Row) -> dict[str, object]:
    command = json.loads(row["command_json"])
    command.pop("diagnostic_id", None)
    return {
        "id": row["id"],
        "connection_id": row["connection_id"],
        "state": row["state"],
        "transport": row["transport"],
        "command": command,
        "reply": json.loads(row["reply_json"]),
        "error": DIAGNOSTIC_ERRORS.get(row["error_code"], "联调异常"),
        "elapsed_ms": row["elapsed_ms"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


class Diagnostics:
    def __init__(self, stations: "Stations") -> None:
        self.stations, self.db = stations, stations.db
        self.live = LiveDiagnostics()

    @staticmethod
    def expire(connection: sqlite3.Connection, station: sqlite3.Row) -> None:
        connection.execute(
            "UPDATE station_diagnostics SET state='failed',error_code=CASE WHEN expires_at<=? THEN 'expired' ELSE 'changed' END WHERE station_id=? AND state='pending' AND (expires_at<=? OR boot_id<>? OR field_revision<>? OR station_revision<>? OR ?=0)",
            (
                time.time(),
                station["id"],
                time.time(),
                station["boot_id"],
                station["field_revision"],
                station["revision"],
                station["enabled"],
            ),
        )

    def create(self, station_id: str, values: DiagnosticInput) -> dict[str, object]:
        fingerprint = hashlib.sha256(values.model_dump_json().encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            station = self.stations.require(connection, station_id)
            self.expire(connection, station)
            existing = connection.execute(
                "SELECT * FROM station_diagnostics WHERE id=?", (values.request_id.hex,)
            ).fetchone()
            if existing:
                if existing["station_id"] != station_id or existing["request_hash"] != fingerprint:
                    raise BusinessError(409, "相同联调操作编号不能修改内容")
                return summary(existing)
            config = FieldConfig.model_validate_json(station["field_config_json"])
            if time.time() - station["last_seen"] >= 12 or not station["enabled"]:
                raise BusinessError(409, "工位离线或停用，请先连接工位")
            if station["diagnostic_protocol"] not in {1, 2}:
                raise BusinessError(409, "请升级并重启工位端，以支持现场联调")
            if (
                not config.enabled
                or station["field_revision"] != station["field_applied_revision"]
                or station["field_state"] != "listening"
            ):
                raise BusinessError(409, "请先启用现场通信，并等待工位端口监听成功")
            if values.transport == "twin" and not config.twin_enabled:
                raise BusinessError(409, "请先启用数字孪生结果订阅")
            if connection.execute(
                "SELECT 1 FROM station_diagnostics WHERE station_id=? AND state='pending'",
                (station_id,),
            ).fetchone():
                raise BusinessError(409, "此工位有未完成的联调操作，请等待结果")
            if values.connection_id:
                self.live.require(station, values.connection_id, values.transport)
            app_id, app_revision = "", 0
            if values.command.type == "start":
                app = connection.execute(
                    "SELECT * FROM detection_apps WHERE station_id=? AND external_code=? AND deleted_at IS NULL",
                    (station_id, values.command.code),
                ).fetchone()
                if not app:
                    raise BusinessError(404, "当前工位没有绑定此指令码的检测应用")
                app_id, app_revision = app["id"], app["revision"]
            command = values.command.model_copy(update={"diagnostic_id": values.request_id})
            connection.execute(
                "INSERT INTO station_diagnostics(id,station_id,boot_id,field_revision,station_revision,app_id,app_revision,request_hash,transport,command_json,created_at,expires_at,connection_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    values.request_id.hex,
                    station_id,
                    station["boot_id"],
                    station["field_revision"],
                    station["revision"],
                    app_id,
                    app_revision,
                    fingerprint,
                    values.transport,
                    command.model_dump_json(),
                    time.time(),
                    time.time() + 20,
                    values.connection_id.hex if values.connection_id else "",
                ),
            )
            # Keep a bounded recent log. Original detection sessions retain product history.
            connection.execute(
                "DELETE FROM station_diagnostics WHERE station_id=? AND state<>'pending' AND id NOT IN (SELECT id FROM station_diagnostics WHERE station_id=? ORDER BY created_at DESC LIMIT 100)",
                (station_id, station_id),
            )
            return summary(
                connection.execute(
                    "SELECT * FROM station_diagnostics WHERE id=?", (values.request_id.hex,)
                ).fetchone()
            )

    @staticmethod
    def authorize(
        connection: sqlite3.Connection, station: sqlite3.Row, command: FieldCommand
    ) -> None:
        if command.diagnostic_id is None:
            return
        row = connection.execute(
            "SELECT * FROM station_diagnostics WHERE id=? AND station_id=?",
            (command.diagnostic_id.hex, station["id"]),
        ).fetchone()
        if (
            not row
            or row["state"] != "pending"
            or row["expires_at"] <= time.time()
            or row["boot_id"] != station["boot_id"]
            or row["field_revision"] != station["field_revision"]
            or row["station_revision"] != station["revision"]
            or row["command_json"] != command.model_dump_json()
        ):
            raise BusinessError(409, "联调操作已过期或配置已变化，请查询原检测请求")
        if command.type == "start":
            app = connection.execute(
                "SELECT revision,deleted_at FROM detection_apps WHERE id=?", (row["app_id"],)
            ).fetchone()
            if not app or app["deleted_at"] or app["revision"] != row["app_revision"]:
                raise BusinessError(409, "检测应用已更新，请重新发起联调")

    def exchange(
        self, connection: sqlite3.Connection, station: sqlite3.Row, report: pb.DiagnosticReport
    ) -> pb.DiagnosticTask | None:
        self.expire(connection, station)
        if report.id:
            row = connection.execute(
                "SELECT * FROM station_diagnostics WHERE id=? AND station_id=? AND boot_id=? AND state='pending'",
                (report.id, station["id"], station["boot_id"]),
            ).fetchone()
            if row:
                if (
                    report.error_code not in DIAGNOSTIC_ERRORS
                    or not 0 <= report.elapsed_ms <= 60000
                    or len(report.reply_json.encode()) > MAX_REPLY
                ):
                    raise BusinessError(422, "联调回执无效")
                try:
                    reply = json.loads(report.reply_json or "{}")
                    command = FieldCommand.model_validate_json(row["command_json"])
                    if not isinstance(reply, dict):
                        raise ValueError()
                    if not report.error_code:
                        if reply.get("version") != 1 or reply.get("type") not in {
                            "snapshot",
                            "error",
                        }:
                            raise ValueError()
                        if reply["type"] == "snapshot":
                            session = connection.execute(
                                "SELECT station_id,context_json FROM detection_sessions WHERE id=?",
                                (reply.get("session_id"),),
                            ).fetchone()
                            if (
                                not session
                                or session["station_id"] != station["id"]
                                or reply.get("station_id") != station["id"]
                                or reply.get("request_id") != command.request_id.hex
                                or json.loads(session["context_json"])
                                .get("external_trigger", {})
                                .get("request_id")
                                != command.request_id.hex
                            ):
                                raise ValueError()
                except (ValueError, TypeError):
                    raise BusinessError(422, "联调回执与检测请求不匹配") from None
                connection.execute(
                    "UPDATE station_diagnostics SET state=?,error_code=?,reply_json=?,elapsed_ms=? WHERE id=?",
                    (
                        "failed"
                        if report.error_code or reply.get("type") == "error"
                        else "succeeded",
                        report.error_code,
                        json.dumps(reply, ensure_ascii=False),
                        report.elapsed_ms,
                        row["id"],
                    ),
                )
        row = connection.execute(
            "SELECT * FROM station_diagnostics WHERE station_id=? AND state='pending'",
            (station["id"],),
        ).fetchone()
        if not row or station["diagnostic_protocol"] not in {1, 2}:
            return None
        return pb.DiagnosticTask(
            id=row["id"],
            field_revision=row["field_revision"],
            transport=row["transport"],
            command_json=row["command_json"],
            expires_at=row["expires_at"],
            connection_id=row["connection_id"],
        )

    def connection(self, station_id: str, values: LiveInput) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            station = self.stations.require(connection, station_id)
            if values.action != "disconnect":
                config = FieldConfig.model_validate_json(station["field_config_json"])
                if (
                    station["diagnostic_protocol"] != 2
                    or not station["enabled"]
                    or time.time() - station["last_seen"] >= 12
                    or station["field_state"] != "listening"
                    or station["field_revision"] != station["field_applied_revision"]
                    or not config.enabled
                    or (values.transport == "twin" and not config.twin_enabled)
                ):
                    raise BusinessError(409, "请确认工位已更新且在线，并启用对应现场通信端口")
            result = self.live.control(station, values)
            if values.action == "disconnect":
                connection.execute(
                    "UPDATE station_diagnostics SET state='failed',error_code='unavailable' WHERE station_id=? AND connection_id=? AND state='pending'",
                    (station_id, values.connection_id.hex),
                )
            return result

    def snapshot(self, station_id: str) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            station = self.stations.require(connection, station_id)
            self.expire(connection, station)
            online = time.time() - station["last_seen"] < 12
            current = (
                online
                and station["enabled"]
                and station["diagnostic_protocol"] in {1, 2}
                and station["field_revision"] == station["field_applied_revision"]
                and station["field_state"] == "listening"
            )
            jobs = [
                summary(row)
                for row in connection.execute(
                    "SELECT * FROM station_diagnostics WHERE station_id=? ORDER BY created_at DESC LIMIT 20",
                    (station_id,),
                )
            ]
            apps = [
                dict(row)
                for row in connection.execute(
                    "SELECT id,name,external_code,revision,config_json FROM detection_apps WHERE station_id=? AND external_code<>'' AND deleted_at IS NULL ORDER BY name LIMIT 200",
                    (station_id,),
                )
            ]
            for app in apps:
                app["plans"] = [
                    {
                        key: plan.get(key, "")
                        for key in (
                            "id",
                            "name",
                            "inspection_item",
                            "match",
                            "model_name",
                            "source_name",
                        )
                    }
                    for plan in json.loads(app.pop("config_json")).get("plans", [])
                ]
            row = connection.execute(
                "SELECT * FROM detection_sessions WHERE station_id=? ORDER BY created_at DESC LIMIT 1",
                (station_id,),
            ).fetchone()
            detection = None
            if row:
                context = json.loads(row["context_json"])
                detection = {
                    "id": row["id"],
                    "state": row["state"],
                    "error": row["error"],
                    "end_reason": row["end_reason"],
                    "replaces_session_id": row["replaces_session_id"],
                    "replaced_by_session_id": row["replaced_by_session_id"],
                    "processed": row["processed"],
                    "source_id": row["source_id"],
                    "plugin_name": context["plugin_name"],
                    "model_name": context["model_name"],
                    "plan_name": context.get("plan_name", ""),
                    "inspection_item": context.get("inspection_item", ""),
                    "categories": context["categories"],
                    "product_id": context.get("external_trigger", {}).get("product_id", ""),
                    "request_id": context.get("external_trigger", {}).get("request_id", ""),
                    "result": None,
                    "judgment": judgment(
                        row["state"],
                        json.loads(row["result_json"]) if row["state"] == "completed" else None,
                    ),
                    "final_scene": json.loads(row["result_json"]).get("scene")
                    if row["state"] == "completed"
                    else None,
                }
            result: dict[str, object] = {
                "communication": {
                    "state": station["field_state"] if online else "offline",
                    "error": FIELD_ERRORS.get(station["field_error"], "通信状态异常"),
                    "revision": station["field_revision"],
                    "applied_revision": station["field_applied_revision"],
                    "config_error": ERRORS.get(station["config_error"], "工位配置异常"),
                },
                "online": online,
                "diagnostic_protocol": station["diagnostic_protocol"],
                "metrics": FieldMetrics.model_validate_json(
                    station["field_metrics_json"]
                ).model_dump(mode="json")
                if current
                else None,
                "last_seen": station["last_seen"],
                "jobs": jobs,
                "live": self.live.snapshot(station),
                "applications": apps,
                "detection": detection,
                "captures": json.loads(station["detection_status_json"])
                if online and station["revision"] == station["applied_revision"]
                else [],
            }
        if (
            detection
            and self.stations.detection
            and detection["state"] in {"loading", "waiting", "running"}
        ):
            detection["result"] = self.stations.detection.latest(
                str(detection["id"]), include_image=False
            )
            detection["judgment"] = judgment(str(detection["state"]), detection["result"])
        return result
