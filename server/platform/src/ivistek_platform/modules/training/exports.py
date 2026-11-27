"""Durable ONNX export outbox; conversion and resources cross the trainer RPC boundary."""

import hashlib
import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import grpc
from ivistek_contracts.v1 import training_pb2 as pb
from pydantic import BaseModel, ConfigDict, Field

from ..projects.models import BusinessError, new_id, now
from ..projects.repository import require_project
from .models import TERMINAL

if TYPE_CHECKING:
    from .service import TrainingService


class ExportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    image_size: int = Field(default=640, ge=64, le=1280, multiple_of=32)
    dynamic: bool = False


def summary(row: sqlite3.Row) -> dict[str, object]:
    return {
        key: row[key]
        for key in (
            "id",
            "model_id",
            "state",
            "error",
            "log_tail",
            "sha256",
            "size_bytes",
            "created_at",
            "updated_at",
        )
    } | {
        "options": json.loads(row["options_json"]),
        "cancel_requested": bool(row["cancel_requested"]),
    }


class ModelExports:
    def __init__(self, training: "TrainingService") -> None:
        self.training = training
        self.db, self.client = training.db, training.client
        self.root = training.root / "exports"
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.thread = threading.Thread(target=self.run, name="model-export-outbox", daemon=True)
        self.thread.start()

    def create(self, project_id: str, model_id: str, values: ExportCreate) -> dict[str, object]:
        options = json.dumps(values.model_dump(exclude={"request_id"}), sort_keys=True)
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            if not connection.execute(
                "SELECT 1 FROM model_versions WHERE id=? AND project_id=?", (model_id, project_id)
            ).fetchone():
                raise BusinessError(404, "模型版本不存在")
            old = connection.execute(
                "SELECT * FROM model_exports WHERE project_id=? AND request_id=?",
                (project_id, values.request_id.hex),
            ).fetchone()
            if old:
                if old["model_id"] != model_id or old["options_json"] != options:
                    raise BusinessError(409, "相同请求不能更改导出模型或参数")
                return summary(old)
            if connection.execute(
                "SELECT 1 FROM model_exports WHERE model_id=? AND options_json=? AND state NOT IN ('succeeded','failed','cancelled','interrupted')",
                (model_id, options),
            ).fetchone():
                raise BusinessError(409, "相同参数的导出正在处理中，请查看导出记录")
            if (
                connection.execute(
                    "SELECT count(*) FROM model_exports WHERE state NOT IN ('succeeded','failed','cancelled','interrupted')"
                ).fetchone()[0]
                >= 20
            ):
                raise BusinessError(429, "模型导出队列已满，请等待现有任务完成")
            job_id, timestamp = new_id(), now()
            connection.execute(
                "INSERT INTO model_exports(id,project_id,model_id,request_id,options_json,state,created_at,updated_at) VALUES (?,?,?,?,?,'preparing',?,?)",
                (
                    job_id,
                    project_id,
                    model_id,
                    values.request_id.hex,
                    options,
                    timestamp,
                    timestamp,
                ),
            )
            row = connection.execute("SELECT * FROM model_exports WHERE id=?", (job_id,)).fetchone()
        self.wake.set()
        return summary(row)

    def list(
        self, project_id: str, model_id: str, page: int, page_size: int = 20
    ) -> dict[str, object]:
        self.training.model(project_id, model_id)
        with self.db.connect() as connection:
            total = connection.execute(
                "SELECT count(*) FROM model_exports WHERE project_id=? AND model_id=?",
                (project_id, model_id),
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM model_exports WHERE project_id=? AND model_id=? ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                (project_id, model_id, page_size, (page - 1) * page_size),
            ).fetchall()
        return {
            "items": [summary(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    def get(self, project_id: str, model_id: str, job_id: str) -> sqlite3.Row:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM model_exports WHERE id=? AND project_id=? AND model_id=?",
                (job_id, project_id, model_id),
            ).fetchone()
        if not row:
            raise BusinessError(404, "模型导出任务不存在")
        return row

    def cancel(self, project_id: str, model_id: str, job_id: str) -> dict[str, object]:
        self.get(project_id, model_id, job_id)
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE model_exports SET cancel_requested=1,updated_at=? WHERE id=? AND state NOT IN ('succeeded','failed','cancelled','interrupted')",
                (now(), job_id),
            )
        self.wake.set()
        return summary(self.get(project_id, model_id, job_id))

    def file(self, project_id: str, model_id: str, job_id: str) -> Path:
        row = self.get(project_id, model_id, job_id)
        if row["state"] != "succeeded":
            raise BusinessError(409, "ONNX 尚未导出完成")
        path = self.root / f"{row['id']}.onnx"
        if not path.is_file():
            raise BusinessError(409, "导出文件缺失，请重新导出")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != row["sha256"]:
                raise BusinessError(409, "导出文件校验失败，请重新导出")
        return path

    def update(self, job_id: str, **fields: object) -> None:
        if not fields.keys() <= {
            "state",
            "error",
            "log_tail",
            "remote_accepted",
            "sha256",
            "size_bytes",
        }:
            raise ValueError("Unsupported export fields")
        with self.db.connect(write=True) as connection:
            connection.execute(
                f"UPDATE model_exports SET {','.join(key + '=?' for key in fields)},updated_at=? WHERE id=?",
                (*fields.values(), now(), job_id),
            )

    def reconcile(self, project_id: str, model_id: str, job_id: str) -> None:
        row = self.get(project_id, model_id, job_id)
        if row["state"] in TERMINAL:
            return
        try:
            remote = self.client.get(job_id, cancel=bool(row["cancel_requested"]))
        except grpc.RpcError as error:
            if error.code() != grpc.StatusCode.NOT_FOUND:
                raise
            if row["remote_accepted"]:
                raise BusinessError(
                    409, "训练端导出记录缺失，未自动重新执行，请重新创建导出。"
                ) from error
            if row["cancel_requested"]:
                self.update(job_id, state="cancelled", error="")
                return
            path = self.training.model_file(project_id, model_id)
            model = self.training.model(project_id, model_id)
            self.update(job_id, state="transferring", error="")
            self.client.upload(path, str(model["sha256"]))
            if self.stop.is_set() or self.get(project_id, model_id, job_id)["cancel_requested"]:
                return
            options = json.loads(row["options_json"])
            remote = self.client.submit_export(
                pb.OnnxExportSpec(
                    id=job_id,
                    weights_sha256=str(model["sha256"]),
                    **options,
                )
            )
        if remote.state not in TERMINAL | {"queued", "running", "cancelling"}:
            raise BusinessError(502, "训练端返回未知导出状态")
        self.update(
            job_id,
            remote_accepted=1,
            state="collecting" if remote.state == "succeeded" else remote.state,
            error=remote.error,
            log_tail=remote.log_tail,
        )
        if remote.state == "succeeded":
            self.root.mkdir(parents=True, exist_ok=True)
            self.client.download(remote, self.root / f"{job_id}.onnx")
            self.update(
                job_id,
                state="succeeded",
                error="",
                sha256=remote.artifact_sha256,
                size_bytes=remote.artifact_size,
            )

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                with self.db.connect() as connection:
                    pending = connection.execute(
                        "SELECT id,project_id,model_id FROM model_exports WHERE state NOT IN ('succeeded','failed','cancelled','interrupted') ORDER BY created_at,id"
                    ).fetchall()
                for row in pending:
                    if self.stop.is_set():
                        break
                    try:
                        self.reconcile(row["project_id"], row["model_id"], row["id"])
                    except grpc.RpcError as error:
                        transient = error.code() in {
                            grpc.StatusCode.UNAVAILABLE,
                            grpc.StatusCode.DEADLINE_EXCEEDED,
                            grpc.StatusCode.RESOURCE_EXHAUSTED,
                            grpc.StatusCode.CANCELLED,
                        }
                        fields: dict[str, object] = {
                            "error": "训练服务暂时不可用或传输繁忙，正在重试。"
                        }
                        if not transient:
                            fields = {
                                "state": "failed",
                                "error": f"导出请求失败：{error.details()}",
                            }
                        self.update(row["id"], **fields)
                    except BusinessError as error:
                        self.update(row["id"], state="failed", error=error.message)
                    except (OSError, ValueError) as error:
                        self.update(
                            row["id"], error=f"模型传输或保存失败，将自动重试：{str(error)[:500]}"
                        )
            except Exception:
                logging.getLogger(__name__).exception("Model export reconciliation failed")
            self.wake.wait(2)
            self.wake.clear()
