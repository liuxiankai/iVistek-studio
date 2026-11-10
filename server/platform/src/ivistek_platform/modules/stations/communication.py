"""Versioned station-owned transport settings. Credentials are never returned to browsers."""

import hashlib
import time
from uuid import UUID

from ivistek_runtime.field import FieldConfig
from pydantic import Field, ValidationError

from ...infrastructure.database import Database
from ..projects.models import BusinessError, Input, now
from .models import FIELD_ERRORS
from .service import Stations


class CommunicationInput(Input):
    revision: int = Field(ge=0)
    request_id: UUID
    enabled: bool = False
    host: str = Field(default="127.0.0.1", max_length=80)
    tcp_port: int = Field(default=18800, ge=1024, le=65535)
    twin_enabled: bool = False
    twin_port: int = Field(default=18801, ge=1024, le=65535)
    token: str | None = Field(default=None, max_length=128, repr=False)


class Communications:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, station_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = Stations.require(connection, station_id)
            config = FieldConfig.model_validate_json(row["field_config_json"]).model_dump()
            config["has_token"] = bool(config.pop("token"))
            online = time.time() - row["last_seen"] < 12
            return config | {
                "revision": row["field_revision"],
                "applied_revision": row["field_applied_revision"],
                "protocol": row["field_protocol"],
                "state": row["field_state"] if online else "offline",
                "error": FIELD_ERRORS.get(row["field_error"], "通信异常"),
                "online": online,
            }

    def save(self, station_id: str, values: CommunicationInput) -> dict[str, object]:
        fingerprint = hashlib.sha256(values.model_dump_json().encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            row = Stations.require(connection, station_id)
            replay = connection.execute(
                "SELECT * FROM field_config_versions WHERE request_id=?", (values.request_id.hex,)
            ).fetchone()
            if replay:
                if replay["station_id"] != station_id or replay["request_hash"] != fingerprint:
                    raise BusinessError(409, "同一次保存不能更改通信配置")
            else:
                if values.revision != row["field_revision"]:
                    raise BusinessError(409, "通信配置已被修改，请重新打开后编辑")
                old = FieldConfig.model_validate_json(row["field_config_json"])
                payload = values.model_dump(exclude={"request_id", "revision"})
                payload["token"] = old.token if values.token is None else values.token
                try:
                    config = FieldConfig.model_validate(payload)
                except ValidationError:
                    raise BusinessError(
                        422, "请检查监听 IP、不同端口及 32～128 位无空白 ASCII 现场通信凭据"
                    ) from None
                raw, revision = config.model_dump_json(), row["field_revision"] + 1
                connection.execute(
                    "UPDATE stations SET field_config_json=?,field_revision=? WHERE id=?",
                    (raw, revision, station_id),
                )
                connection.execute(
                    "INSERT INTO field_config_versions VALUES (?,?,?,?,?,?)",
                    (station_id, revision, values.request_id.hex, fingerprint, raw, now()),
                )
                # Changing transport credentials/endpoints must not silently resume an old job.
                connection.execute(
                    "UPDATE detection_sessions SET state='failed',error='现场通信配置已变化，请重新发起检测',updated_at=? WHERE station_id=? AND state IN ('loading','waiting','running') AND json_extract(context_json,'$.external_trigger') IS NOT NULL",
                    (now(), station_id),
                )
        return self.get(station_id)
