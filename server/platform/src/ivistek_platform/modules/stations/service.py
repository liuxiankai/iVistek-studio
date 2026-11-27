"""Persistent station registration, optimistic configuration and station initiated leases."""

import hashlib
import hmac
import io
import json
import math
import re
import sqlite3
import time
from typing import Protocol

from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.diagnostics import FieldMetrics
from ivistek_runtime.media import MAX_FRAGMENT_BYTES, Fragment, VideoBuffer
from ivistek_runtime.video import MAX_FRAME_BYTES, MAX_FRAME_DIMENSION
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from ...infrastructure.database import Database
from ..projects.models import BusinessError, now
from .diagnostics import Diagnostics
from .models import ERRORS, STATES, StationConfigInput
from .preview import Frame, Previews
from .video_relay import VideoRelay, validate_fragment

ONLINE_SECONDS = 12


class DetectionGateway(Protocol):
    def assignments(
        self, connection: sqlite3.Connection, station: sqlite3.Row
    ) -> list[pb.DetectionCapture]: ...

    def accept(self, request: pb.StationFrame) -> bool: ...

    def latest(
        self, identifier: str, *, include_image: bool = True
    ) -> dict[str, object] | None: ...


class FieldGateway(Protocol):
    def command(self, request: pb.FieldCommandRequest) -> dict[str, object]: ...


def public_sources(raw: str) -> list[dict[str, object]]:
    sources = json.loads(raw)
    for source in sources:
        source["has_password"] = bool(source.pop("password", ""))
    return sources


def station_summary(row: sqlite3.Row) -> dict[str, object]:
    online = time.time() - row["last_seen"] < ONLINE_SECONDS
    return {
        key: row[key]
        for key in (
            "id",
            "name",
            "hostname",
            "os",
            "agent_version",
            "revision",
            "applied_revision",
            "created_at",
            "updated_at",
        )
    } | {
        "enabled": bool(row["enabled"]),
        "online": online,
        "last_seen": row["last_seen"],
        "detection_protocol": row["detection_protocol"],
        "sources": public_sources(row["config_json"]),
        "statuses": json.loads(row["status_json"])
        if online and row["applied_revision"] == row["revision"]
        else [],
        "config_error": ERRORS.get(row["config_error"], "工位配置异常"),
        "config_state": "offline"
        if not online
        else "error"
        if row["config_error"]
        else "applied"
        if row["applied_revision"] == row["revision"]
        else "pending",
    }


class Stations:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.previews = Previews()
        self.videos = VideoRelay()
        self.detection: DetectionGateway | None = None
        self.field: FieldGateway | None = None
        self.diagnostics = Diagnostics(self)

    def start(self) -> None:
        # Never claim an old heartbeat is current after a platform restart.
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE stations SET last_seen=0,status_json='[]',detection_status_json='[]'"
            )
            connection.execute(
                "UPDATE station_diagnostics SET state='failed',error_code='restarted' WHERE state='pending'"
            )

    @staticmethod
    def require(connection: sqlite3.Connection, station_id: str) -> sqlite3.Row:
        row = connection.execute("SELECT * FROM stations WHERE id=?", (station_id,)).fetchone()
        if not row:
            raise BusinessError(404, "工位尚未注册，请先启动工位程序并连接平台")
        return row

    def list(self, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            total = connection.execute("SELECT count(*) FROM stations").fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM stations ORDER BY created_at,id LIMIT ? OFFSET ?",
                (
                    page_size,
                    (page - 1) * page_size,
                ),
            )
            return {
                "items": [station_summary(row) for row in rows],
                "page": page,
                "page_size": page_size,
                "total": total,
            }

    def get(self, station_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return station_summary(self.require(connection, station_id))

    def configure(self, station_id: str, values: StationConfigInput) -> dict[str, object]:
        fingerprint = hashlib.sha256(values.model_dump_json().encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            row = self.require(connection, station_id)
            replay = connection.execute(
                "SELECT * FROM station_config_versions WHERE station_id=? AND request_id=?",
                (station_id, values.request_id.hex),
            ).fetchone()
            if replay:
                if replay["request_hash"] != fingerprint:
                    raise BusinessError(409, "同一次保存请求不能更改配置")
                return station_summary(row)
            if row["revision"] != values.revision:
                raise BusinessError(409, "工位配置已被修改，请重新加载后再保存")
            old = {source["id"]: source for source in json.loads(row["config_json"])}
            sources = []
            for source in values.sources:
                value = source.model_dump(mode="json")
                value["id"] = source.id.hex
                if source.kind == "file":
                    value["password"] = ""
                elif source.password is None:
                    previous = old.get(source.id.hex)
                    # Never silently carry a credential to a different endpoint/account.
                    if (
                        previous
                        and previous["password"]
                        and (previous["address"], previous["username"])
                        != (source.address, source.username)
                    ):
                        raise BusinessError(
                            409, "更换 RTSP 地址或账号时，请重新填写密码，或明确清除密码"
                        )
                    value["password"] = (
                        previous["password"] if previous and previous["kind"] == "rtsp" else ""
                    )
                sources.append(value)
            revision, timestamp = row["revision"] + 1, now()
            raw = json.dumps(sources, ensure_ascii=False)
            version = json.dumps(
                {"name": values.name, "enabled": values.enabled, "sources": sources},
                ensure_ascii=False,
            )
            connection.execute(
                "UPDATE stations SET name=?,enabled=?,revision=?,config_json=?,config_error='',updated_at=? WHERE id=?",
                (values.name, int(values.enabled), revision, raw, timestamp, station_id),
            )
            connection.execute(
                "INSERT INTO station_config_versions VALUES (?,?,?,?,?,?)",
                (station_id, revision, values.request_id.hex, fingerprint, version, timestamp),
            )
            self.previews.clear(station_id)
            self.videos.clear(station_id)
            return station_summary(self.require(connection, station_id))

    def history(self, station_id: str, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require(connection, station_id)
            rows = connection.execute(
                "SELECT revision,config_json,created_at FROM station_config_versions WHERE station_id=? ORDER BY revision DESC LIMIT ? OFFSET ?",
                (station_id, page_size, (page - 1) * page_size),
            )
            items = []
            for row in rows:
                config = json.loads(row["config_json"])
                items.append(
                    {
                        "revision": row["revision"],
                        "created_at": row["created_at"],
                        "name": config["name"],
                        "enabled": config["enabled"],
                        "sources": public_sources(json.dumps(config["sources"])),
                    }
                )
            total = connection.execute(
                "SELECT count(*) FROM station_config_versions WHERE station_id=?", (station_id,)
            ).fetchone()[0]
            return {"items": items, "total": total, "page": page, "page_size": page_size}

    @staticmethod
    def identity(identity: pb.StationIdentity) -> str:
        if (
            not re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", identity.station_id)
            or not re.fullmatch(r"[0-9a-f]{64}", identity.registration_key)
            or not re.fullmatch(r"[0-9a-f]{32}", identity.boot_id)
        ):
            raise BusinessError(422, "工位身份格式无效")
        return hashlib.sha256(identity.registration_key.encode()).hexdigest()

    @staticmethod
    def owner(
        row: sqlite3.Row, identity: pb.StationIdentity, digest: str, *, current_boot: bool = False
    ) -> None:
        if not hmac.compare_digest(row["registration_hash"], digest):
            raise BusinessError(
                403, "工位编号已由其他安装实例注册，请恢复原身份文件或使用新的工位编号"
            )
        if row["boot_id"] != identity.boot_id and (
            current_boot or time.time() - row["last_seen"] < ONLINE_SECONDS
        ):
            raise BusinessError(409, "相同工位编号已有在线实例，请停止重复实例后重试")

    def heartbeat(self, request: pb.StationHeartbeat) -> pb.StationAssignment:
        digest = self.identity(request.identity)
        if request.protocol_major != 1:
            raise BusinessError(409, "工位协议版本不匹配")
        try:
            if (
                request.diagnostic_protocol not in {0, 1, 2}
                or len(request.field_metrics_json.encode()) > 4096
            ):
                raise ValueError()
            metrics = FieldMetrics.model_validate_json(request.field_metrics_json or "{}")
            if metrics.controller_clients + metrics.twin_clients > 8:
                raise ValueError()
        except (ValueError, ValidationError):
            raise BusinessError(422, "工位通信诊断状态无效") from None
        if any(
            len(value) > limit or any(ord(c) < 32 for c in value)
            for value, limit in (
                (request.hostname, 200),
                (request.os, 100),
                (request.agent_version, 50),
            )
        ):
            raise BusinessError(422, "工位信息格式无效")
        if (
            len(request.sources) > 8
            or len(request.detection_statuses) > 1
            or request.detection_protocol not in {0, 1}
            or request.config_error not in {"", "config_invalid"}
            or request.field_protocol not in {0, 1}
            or request.field_state not in {"", "disabled", "listening", "error", "paused"}
            or request.field_error
            not in {"", "listen_failed", "tls_required", "invalid_config", "platform_unavailable"}
        ):
            raise BusinessError(422, "工位状态无效")
        states = []
        ids = set()
        for status in request.sources:
            if (
                status.source_id in ids
                or not re.fullmatch(r"[0-9a-f]{32}", status.source_id)
                or status.state not in STATES
                or status.error_code not in ERRORS
                or status.width > 16384
                or status.height > 16384
            ):
                raise BusinessError(422, "视频源状态无效")
            ids.add(status.source_id)
            states.append(
                {
                    "source_id": status.source_id,
                    "state": status.state,
                    "error": ERRORS[status.error_code],
                    "width": status.width,
                    "height": status.height,
                }
            )
        detection_states = []
        for item in request.detection_statuses:
            status = item.status
            if (
                not re.fullmatch(r"[0-9a-f]{32}", item.session_id)
                or not re.fullmatch(r"[0-9a-f]{32}", status.source_id)
                or status.state not in STATES
                or status.error_code not in ERRORS
                or status.width > 16384
                or status.height > 16384
            ):
                raise BusinessError(422, "检测采集状态无效")
            detection_states.append(
                {
                    "session_id": item.session_id,
                    "source_id": status.source_id,
                    "state": status.state,
                    "error": ERRORS[status.error_code],
                }
            )
        with self.db.connect(write=True) as connection:
            row = connection.execute(
                "SELECT * FROM stations WHERE id=?", (request.identity.station_id,)
            ).fetchone()
            if not row:
                if request.applied_revision:
                    raise BusinessError(409, "平台注册记录不存在，请重新连接")
                if connection.execute("SELECT count(*) FROM stations").fetchone()[0] >= 500:
                    raise BusinessError(429, "工位注册数量达到上限")
                timestamp = now()
                connection.execute(
                    "INSERT INTO stations(id,name,registration_hash,boot_id,hostname,os,agent_version,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        request.identity.station_id,
                        request.identity.station_id,
                        digest,
                        request.identity.boot_id,
                        request.hostname,
                        request.os,
                        request.agent_version,
                        timestamp,
                        timestamp,
                    ),
                )
                row = self.require(connection, request.identity.station_id)
            self.owner(row, request.identity, digest)
            if request.field_revision > row["field_revision"]:
                raise BusinessError(409, "平台通信配置版本落后，请重新确认平台数据")
            connection.execute(
                "UPDATE stations SET field_protocol=?,field_applied_revision=?,field_state=?,field_error=? WHERE id=?",
                (
                    request.field_protocol,
                    request.field_revision,
                    request.field_state or "disabled",
                    request.field_error,
                    row["id"],
                ),
            )
            if request.applied_revision > row["revision"]:
                raise BusinessError(409, "平台配置版本落后于工位，请重新连接并确认平台数据目录")
            sources = json.loads(row["config_json"])
            if request.applied_revision == row["revision"] and not ids <= {
                source["id"] for source in sources
            }:
                raise BusinessError(422, "工位返回未配置的视频源")
            if row["boot_id"] != request.identity.boot_id:
                self.previews.clear(row["id"])
                self.videos.clear(row["id"])
            connection.execute(
                "UPDATE stations SET boot_id=?,hostname=?,os=?,agent_version=?,applied_revision=?,status_json=?,config_error=?,last_seen=? WHERE id=?",
                (
                    request.identity.boot_id,
                    request.hostname,
                    request.os,
                    request.agent_version,
                    request.applied_revision,
                    json.dumps(states, ensure_ascii=False),
                    request.config_error,
                    time.time(),
                    row["id"],
                ),
            )
            enabled_sources = {s["id"] for s in sources if s["enabled"]}
            connection.execute(
                "UPDATE stations SET detection_protocol=?,detection_status_json=? WHERE id=?",
                (
                    request.detection_protocol,
                    json.dumps(detection_states, ensure_ascii=False),
                    row["id"],
                ),
            )
            current = self.require(connection, row["id"])
            connection.execute(
                "UPDATE stations SET diagnostic_protocol=?,field_metrics_json=? WHERE id=?",
                (request.diagnostic_protocol, metrics.model_dump_json(), row["id"]),
            )
            current = self.require(connection, row["id"])
            diagnostic_task = self.diagnostics.exchange(
                connection, current, request.diagnostic_report
            )
            return pb.StationAssignment(
                protocol_major=1,
                revision=row["revision"],
                enabled=bool(row["enabled"]),
                sources=[pb.VideoSource(**source) for source in sources],
                preview_sources=[
                    source
                    for source in self.previews.wanted(row["id"])
                    if row["enabled"] and source in enabled_sources
                ],
                preview_lease_seconds=5,
                video_sources=[
                    source
                    for source in self.videos.wanted(row["id"])
                    if row["enabled"] and source in enabled_sources
                ],
                field_revision=current["field_revision"],
                field_config_json=current["field_config_json"]
                if current["enabled"]
                else '{"enabled":false}',
                detection_captures=self.detection.assignments(connection, current)
                if self.detection
                else [],
                diagnostic_task=diagnostic_task,
                diagnostic_live_json=self.diagnostics.live.exchange(
                    current, request.diagnostic_live_json
                ),
            )

    def frame(self, request: pb.StationFrame) -> bool:
        digest = self.identity(request.identity)
        if (
            not re.fullmatch(r"[0-9a-f]{32}", request.source_id)
            or not 0 < len(request.jpeg) <= MAX_FRAME_BYTES
            or request.sequence < 1
            or not math.isfinite(request.capture_time_ms)
            or request.capture_time_ms < 0
        ):
            raise BusinessError(422, "预览画面无效或超过大小限制")
        with self.db.connect() as connection:
            row = self.require(connection, request.identity.station_id)
            self.owner(row, request.identity, digest, current_boot=True)
            sources = json.loads(row["config_json"])
            if (
                not row["enabled"]
                or time.time() - row["last_seen"] >= ONLINE_SECONDS
                or request.revision != row["revision"]
                or request.revision != row["applied_revision"]
                or not any(s["id"] == request.source_id and s["enabled"] for s in sources)
            ):
                return False
            if not request.session_id and request.source_id not in self.previews.wanted(row["id"]):
                return False
            try:
                with Image.open(io.BytesIO(request.jpeg)) as image:
                    if (
                        image.format != "JPEG"
                        or max(image.size) > MAX_FRAME_DIMENSION
                        or min(image.size) < 1
                    ):
                        raise BusinessError(422, "预览图片尺寸或格式无效")
                    # Validate the full JPEG bitstream without allocating and colour-
                    # converting another full-resolution image just for forwarding.
                    image.draft("RGB", (64, 64))
                    image.load()
            except (OSError, ValueError, UnidentifiedImageError) as error:
                raise BusinessError(422, "预览图片无法解码") from error
            if request.session_id:
                return self.detection.accept(request) if self.detection else False
            return self.previews.publish(
                row["id"],
                request.source_id,
                Frame(
                    request.jpeg,
                    request.revision,
                    request.identity.boot_id,
                    request.sequence,
                    time.monotonic(),
                    request.capture_time_ms,
                ),
            )

    def preview_identity(self, station_id: str, source_id: str) -> tuple[int, str]:
        with self.db.connect() as connection:
            row = self.require(connection, station_id)
            source = next(
                (source for source in json.loads(row["config_json"]) if source["id"] == source_id),
                None,
            )
            if not source:
                raise BusinessError(404, "视频源不存在")
            if not row["enabled"] or not source["enabled"]:
                raise BusinessError(409, "工位或视频源已停用")
            if time.time() - row["last_seen"] >= ONLINE_SECONDS:
                raise BusinessError(409, "工位已离线，等待重新连接后再预览")
            if row["applied_revision"] != row["revision"]:
                raise BusinessError(409, "等待工位应用最新配置")
            return row["revision"], row["boot_id"]

    def preview(self, station_id: str, source_id: str) -> Frame | None:
        revision, boot_id = self.preview_identity(station_id, source_id)
        try:
            return self.previews.request(station_id, source_id, revision, boot_id)
        except BlockingIOError as error:
            raise BusinessError(429, str(error)) from error

    def video_preview(self, station_id: str, source_id: str) -> VideoBuffer:
        revision, boot_id = self.preview_identity(station_id, source_id)
        return self.videos.request(station_id, source_id, revision, boot_id)

    def video_fragment(self, request: pb.VideoFragment) -> bool:
        digest = self.identity(request.identity)
        if (
            not re.fullmatch(r"[0-9a-f]{32}", request.source_id)
            or not re.fullmatch(r"[0-9a-f]{32}", request.epoch)
            or not 0 < len(request.data) <= MAX_FRAGMENT_BYTES
            or (request.init and request.sequence != 0)
            or (not request.init and request.sequence < 1)
        ):
            raise BusinessError(422, "视频分片无效或超过大小限制")
        packet = Fragment(
            request.epoch, request.sequence, request.keyframe, request.init, request.data
        )
        try:
            validate_fragment(packet)
        except ValueError as error:
            raise BusinessError(422, "视频分片格式无效") from error
        with self.db.connect() as connection:
            row = self.require(connection, request.identity.station_id)
            self.owner(row, request.identity, digest, current_boot=True)
            if (
                not row["enabled"]
                or time.time() - row["last_seen"] >= ONLINE_SECONDS
                or request.revision != row["revision"]
                or request.revision != row["applied_revision"]
                or not any(
                    s["id"] == request.source_id and s["enabled"]
                    for s in json.loads(row["config_json"])
                )
            ):
                return False
            return self.videos.publish(
                row["id"], request.source_id, request.revision, request.identity.boot_id, packet
            )
