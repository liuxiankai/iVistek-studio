"""Bounded, transactionally paired inspection snapshots; independent of scene rules."""

import base64
import hashlib
import json
import sqlite3
import time
from datetime import UTC
from typing import Literal

from ivistek_runtime.video import MAX_FRAME_BYTES
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ...infrastructure.database import Database
from ..projects.models import BusinessError
from .judgment import judgment


class RecordPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    revision: int = Field(ge=1)
    enabled: bool = True
    save_images: bool = True
    retention_days: int = Field(default=30, ge=1, le=365)
    max_storage_mb: int = Field(default=256, ge=8, le=4096)
    max_per_session: int = Field(default=100, ge=10, le=1000)
    interval_seconds: float = Field(default=2, ge=0.5, le=60)


class RecordQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    page: int = Field(default=1, ge=1, le=100000)
    page_size: int = Field(default=20, ge=1, le=100)
    product_id: str = Field(default="", max_length=100)
    station: str = Field(default="", max_length=100)
    plan: str = Field(default="", max_length=100)
    state: Literal["", "loading", "waiting", "running", "completed", "stopped", "failed"] = ""
    verdict: Literal["", "pass", "fail", "unjudged"] = ""
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None

    @model_validator(mode="after")
    def dates(self) -> "RecordQuery":
        if self.since and self.until and self.since > self.until:
            raise ValueError("开始时间不能晚于结束时间")
        return self


class Records:
    def __init__(self, db: Database) -> None:
        self.db = db

    @staticmethod
    def require(connection: sqlite3.Connection, session_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM detection_sessions WHERE id=?", (session_id,)
        ).fetchone()
        if row is None:
            raise BusinessError(404, "检测记录不存在")
        return row

    @staticmethod
    def policy_row(connection: sqlite3.Connection) -> sqlite3.Row:
        return connection.execute("SELECT * FROM detection_record_policy WHERE id=1").fetchone()

    def policy(self) -> dict[str, object]:
        with self.db.connect() as connection:
            row = dict(self.policy_row(connection))
            row.pop("id")
            row["enabled"], row["save_images"] = bool(row["enabled"]), bool(row["save_images"])
            return row

    def save_policy(self, values: RecordPolicy) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            changed = connection.execute(
                "UPDATE detection_record_policy SET revision=revision+1,enabled=?,save_images=?,retention_days=?,max_storage_mb=?,max_per_session=?,interval_seconds=? WHERE id=1 AND revision=?",
                (
                    values.enabled,
                    values.save_images,
                    values.retention_days,
                    values.max_storage_mb,
                    values.max_per_session,
                    values.interval_seconds,
                    values.revision,
                ),
            ).rowcount
            if not changed:
                raise BusinessError(409, "保存策略已变化，请重新打开后修改")
            # Applying a smaller policy also affects already retained evidence, including active sessions.
            connection.execute(
                "DELETE FROM detection_evidence WHERE id IN (SELECT id FROM (SELECT id,ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY id DESC) AS n FROM detection_evidence) WHERE n>?)",
                (values.max_per_session,),
            )
            self.prune(connection)
        return self.policy()

    def prune(self, connection: sqlite3.Connection | None = None) -> None:
        if connection is None:
            with self.db.connect(write=True) as transaction:
                self.prune(transaction)
            return
        policy = self.policy_row(connection)
        connection.execute(
            "DELETE FROM detection_evidence WHERE recorded_at<?",
            (time.time() - policy["retention_days"] * 86400,),
        )
        policy = self.policy_row(connection)
        excess_bytes = policy["used_bytes"] - policy["max_storage_mb"] * 1024 * 1024
        excess_count = policy["event_count"] - 10000
        while excess_bytes > 0 or excess_count > 0:
            rows = connection.execute(
                "SELECT id,size_bytes FROM detection_evidence ORDER BY id LIMIT 256"
            ).fetchall()
            if not rows:
                break
            last = rows[0]["id"]
            for row in rows:
                last = row["id"]
                excess_bytes -= row["size_bytes"]
                excess_count -= 1
                if excess_bytes <= 0 and excess_count <= 0:
                    break
            connection.execute("DELETE FROM detection_evidence WHERE id<=?", (last,))

    def capture(
        self, connection: sqlite3.Connection, session_id: str, data: dict[str, object], jpeg: bytes
    ) -> None:
        policy = self.policy_row(connection)
        if not policy["enabled"]:
            return
        row = self.require(connection, session_id)
        scene = data["scene"]
        if not isinstance(scene, dict):
            raise ValueError("Invalid scene snapshot")
        signature = hashlib.sha256(
            json.dumps(
                {
                    key: scene.get(key)
                    for key in ("outcome", "terminal", "counts", "details", "message")
                },
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            ).encode()
        ).hexdigest()
        outcome = str(scene["outcome"])
        stamp = time.time()
        if not row["evidence_saved"]:
            reason = "first"
        elif scene.get("terminal"):
            reason = "final"
        elif outcome != row["evidence_outcome"]:
            reason = "judgment"
        elif (
            signature != row["evidence_signature"]
            and stamp - row["evidence_at"] >= policy["interval_seconds"]
        ):
            reason = "scene"
        else:
            return
        if scene.get("terminal"):
            reason = "final"
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False)
        encoded_size = len(payload.encode())
        if encoded_size > 256 * 1024 or len(jpeg) > MAX_FRAME_BYTES:
            raise ValueError("Inspection evidence exceeds its size bound")
        image = jpeg if policy["save_images"] else None
        size = (
            encoded_size
            + (len(image) if image else 0)
            + len(str(scene.get("message", "")).encode())
            + 1024
        )
        inserted = connection.execute(
            "INSERT OR IGNORE INTO detection_evidence(session_id,sequence,reason,outcome,message,created_at,recorded_at,result_json,jpeg,size_bytes) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                session_id,
                data["sequence"],
                reason,
                outcome,
                scene.get("message", ""),
                data["evaluated_at"],
                stamp,
                payload,
                image,
                size,
            ),
        ).rowcount
        if not inserted:
            return
        connection.execute(
            "UPDATE detection_sessions SET evidence_saved=evidence_saved+1,evidence_signature=?,evidence_outcome=?,evidence_at=? WHERE id=?",
            (signature, outcome, stamp, session_id),
        )
        connection.execute(
            "DELETE FROM detection_evidence WHERE session_id=? AND id IN (SELECT id FROM detection_evidence WHERE session_id=? ORDER BY id DESC LIMIT -1 OFFSET ?)",
            (session_id, session_id, policy["max_per_session"]),
        )
        self.prune(connection)

    def search(self, query: RecordQuery) -> dict[str, object]:
        conditions, parameters = [], []
        product = "COALESCE(NULLIF(json_extract(context_json,'$.product_id'),''),json_extract(context_json,'$.external_trigger.product_id'),'')"
        if query.product_id:
            conditions.append(f"{product}=?")
            parameters.append(query.product_id)
        if query.station:
            conditions.append(
                "(station_id=? OR instr(COALESCE(json_extract(context_json,'$.station_name'),''),?)>0)"
            )
            parameters.extend([query.station, query.station])
        if query.plan:
            conditions.append(
                "(json_extract(context_json,'$.plan_id')=? OR instr(COALESCE(json_extract(context_json,'$.plan_name'),''),?)>0)"
            )
            parameters.extend([query.plan, query.plan])
        if query.state:
            conditions.append("state=?")
            parameters.append(query.state)
        final = "(state='completed' AND json_extract(result_json,'$.scene.terminal')=1 AND json_extract(result_json,'$.scene.outcome') IN ('pass','fail'))"
        if query.verdict == "unjudged":
            conditions.append(f"NOT COALESCE({final},0)")
        elif query.verdict:
            conditions.append(f"{final} AND json_extract(result_json,'$.scene.outcome')=?")
            parameters.append(query.verdict)
        for date, operator in ((query.since, ">="), (query.until, "<=")):
            if date:
                conditions.append(f"created_at{operator}?")
                parameters.append(date.astimezone(UTC).isoformat(timespec="microseconds"))
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self.db.connect() as connection:
            total = connection.execute(
                "SELECT count(*) FROM detection_sessions" + where, parameters
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM detection_sessions"
                + where
                + " ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                [*parameters, query.page_size, (query.page - 1) * query.page_size],
            ).fetchall()
            items = []
            for row in rows:
                context = json.loads(row["context_json"])
                items.append(
                    {
                        **{
                            key: row[key]
                            for key in (
                                "id",
                                "app_id",
                                "station_id",
                                "state",
                                "end_reason",
                                "error",
                                "created_at",
                                "ended_at",
                                "processed",
                                "evidence_saved",
                            )
                        },
                        "app_name": context.get("name", ""),
                        "station_name": context.get("station_name", row["station_id"]),
                        "product_id": context.get("product_id")
                        or context.get("external_trigger", {}).get("product_id", ""),
                        "plan_name": context.get("plan_name", "默认方案"),
                        "judgment": judgment(
                            row["state"], json.loads(row["result_json"]), historical=True
                        ),
                    }
                )
            return {
                "items": items,
                "total": total,
                "page": query.page,
                "page_size": query.page_size,
            }

    def events(self, session_id: str, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            row = self.require(connection, session_id)
            total = connection.execute(
                "SELECT count(*) FROM detection_evidence WHERE session_id=?", (session_id,)
            ).fetchone()[0]
            items = connection.execute(
                "SELECT id,sequence,reason,outcome,message,created_at,(jpeg IS NOT NULL) AS has_image FROM detection_evidence WHERE session_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
                (session_id, page_size, (page - 1) * page_size),
            ).fetchall()
            return {
                "items": [dict(item) for item in items],
                "total": total,
                "saved": row["evidence_saved"],
                "page": page,
                "page_size": page_size,
            }

    def event(self, session_id: str, event_id: int) -> dict[str, object]:
        with self.db.connect() as connection:
            session = self.require(connection, session_id)
            row = connection.execute(
                "SELECT * FROM detection_evidence WHERE session_id=? AND id=?",
                (session_id, event_id),
            ).fetchone()
            if row is None:
                raise BusinessError(404, "该关键记录不存在或已按保存策略清理，请刷新列表")
            data = json.loads(row["result_json"])
            data["judgment"] = judgment(session["state"], data, historical=True)
            # Intermediate frames of a completed session are historical observations.
            if not data.get("scene", {}).get("terminal"):
                data["judgment"] = judgment("stopped", data, historical=True)
            if row["jpeg"] is not None:
                data["jpeg_base64"] = base64.b64encode(row["jpeg"]).decode("ascii")
            return {"id": row["id"], "reason": row["reason"], "result": data}
