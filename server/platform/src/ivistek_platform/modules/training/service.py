"""Persistent outbox: platform restarts reconcile existing remote tasks instead of duplicating them."""

import hashlib
import json
import logging
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import grpc
from ivistek_contracts.v1 import training_pb2 as pb

from ...infrastructure.database import Database
from ..datasets.export import DatasetExport
from ..datasets.service import Datasets
from ..projects.models import BusinessError, new_id, now
from ..projects.repository import require_project
from .client import TrainerClient
from .exports import ModelExports
from .history import evidence
from .models import TERMINAL, TrainingCreate


def task_summary(row: sqlite3.Row) -> dict[str, object]:
    return {
        key: row[key]
        for key in (
            "id",
            "project_id",
            "dataset_id",
            "base_model_id",
            "name",
            "state",
            "epoch",
            "error",
            "log_tail",
            "requested_by",
            "created_at",
            "updated_at",
        )
    } | {
        "options": json.loads(row["options_json"]),
        "metrics": json.loads(row["metrics_json"]),
        "cancel_requested": bool(row["cancel_requested"]),
    }


class TrainingService:
    def __init__(self, db: Database, datasets: Datasets, client: TrainerClient, root: Path) -> None:
        self.db, self.datasets, self.client, self.root = db, datasets, client, root
        self.exporter = DatasetExport(datasets)
        self.exports = ModelExports(self)
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None
        self.storage_lock = threading.RLock()

    def start(self) -> None:
        (self.root / "packages").mkdir(parents=True, exist_ok=True)
        (self.root / "models").mkdir(exist_ok=True)
        self.thread = threading.Thread(target=self.run, name="training-outbox", daemon=True)
        self.thread.start()
        self.exports.start()

    def close(self) -> None:
        self.stop.set()
        self.exports.stop.set()
        self.exports.wake.set()
        self.client.close()
        self.wake.set()
        if self.thread:
            self.thread.join(15)
        if self.exports.thread:
            self.exports.thread.join(15)

    def create(
        self, project_id: str, values: TrainingCreate, requested_by: str | None = None
    ) -> dict[str, object]:
        serialized = values.model_dump_json()
        request_hash = hashlib.sha256(serialized.encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            old = connection.execute(
                "SELECT * FROM training_tasks WHERE project_id=? AND request_id=?",
                (project_id, values.request_id.hex),
            ).fetchone()
            if old:
                if old["request_hash"] != request_hash:
                    raise BusinessError(409, "相同请求不能更改训练参数")
                return task_summary(old)
            self.datasets.require_version(connection, project_id, values.dataset_id.hex)
            if values.base_model_id:
                model = connection.execute(
                    "SELECT * FROM model_versions WHERE id=? AND project_id=?",
                    (values.base_model_id.hex, project_id),
                ).fetchone()
                if not model:
                    raise BusinessError(404, "初始模型版本不存在或不属于当前项目")
                old_classes = connection.execute(
                    "SELECT category_id FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                    (model["dataset_id"],),
                ).fetchall()
                new_classes = connection.execute(
                    "SELECT category_id FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                    (values.dataset_id.hex,),
                ).fetchall()
                if [row[0] for row in old_classes] != [
                    row[0] for row in new_classes[: len(old_classes)]
                ]:
                    raise BusinessError(
                        409,
                        "类别序号与初始模型不一致，请基于原数据集创建迭代版本，或使用预训练模型",
                    )
            active = connection.execute(
                "SELECT count(*) FROM training_tasks WHERE state NOT IN ('succeeded','failed','cancelled','interrupted')"
            ).fetchone()[0]
            if active >= 100:
                raise BusinessError(429, "训练队列已满，请等待任务完成")
            job_id, timestamp = new_id(), now()
            connection.execute(
                "INSERT INTO training_tasks(id,project_id,dataset_id,base_model_id,name,request_id,request_hash,options_json,state,created_at,updated_at,requested_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    project_id,
                    values.dataset_id.hex,
                    values.base_model_id.hex if values.base_model_id else None,
                    values.name,
                    values.request_id.hex,
                    request_hash,
                    serialized,
                    "preparing",
                    timestamp,
                    timestamp,
                    requested_by,
                ),
            )
            row = connection.execute(
                "SELECT * FROM training_tasks WHERE id=?", (job_id,)
            ).fetchone()
        self.wake.set()
        return task_summary(row)

    def list(self, project_id: str, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            total = connection.execute(
                "SELECT count(*) FROM training_tasks WHERE project_id=?", (project_id,)
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM training_tasks WHERE project_id=? ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (project_id, page_size, (page - 1) * page_size),
            ).fetchall()
            return {
                "items": [task_summary(row) | {"log_tail": ""} for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def get(self, project_id: str, job_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM training_tasks WHERE id=? AND project_id=?", (job_id, project_id)
            ).fetchone()
            if not row:
                raise BusinessError(404, "训练任务不存在")
            return task_summary(row) | {"evidence": json.loads(row["evidence_json"])}

    def cancel(self, project_id: str, job_id: str) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            # Cancellation remains available after archive to stop existing work.
            row = connection.execute(
                "SELECT * FROM training_tasks WHERE id=? AND project_id=?", (job_id, project_id)
            ).fetchone()
            if not row:
                raise BusinessError(404, "训练任务不存在")
            if row["state"] not in TERMINAL:
                connection.execute(
                    "UPDATE training_tasks SET cancel_requested=1,updated_at=? WHERE id=?",
                    (now(), job_id),
                )
        self.wake.set()
        return self.get(project_id, job_id)

    def models(self, project_id: str, page: int, page_size: int = 20) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            total = connection.execute(
                "SELECT count(*) FROM model_versions WHERE project_id=?", (project_id,)
            ).fetchone()[0]
            rows = connection.execute(
                "SELECT m.*, json_extract(t.options_json,'$.image_size') AS image_size FROM model_versions m JOIN training_tasks t ON t.id=m.id WHERE m.project_id=? ORDER BY m.created_at DESC,m.id LIMIT ? OFFSET ?",
                (project_id, page_size, (page - 1) * page_size),
            ).fetchall()
            return {
                "items": [
                    {
                        key: row[key]
                        for key in (
                            "id",
                            "project_id",
                            "dataset_id",
                            "name",
                            "sha256",
                            "size_bytes",
                            "created_at",
                            "image_size",
                        )
                    }
                    | {"metrics": json.loads(row["metrics_json"])}
                    for row in rows
                ],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def model(self, project_id: str, model_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM model_versions WHERE id=? AND project_id=?", (model_id, project_id)
            ).fetchone()
            if not row:
                raise BusinessError(404, "模型版本不存在")
            result = dict(row)
            result["metrics"] = json.loads(result.pop("metrics_json"))
            return result

    def model_file(self, project_id: str, model_id: str) -> Path:
        with self.db.connect() as connection:
            model = connection.execute(
                "SELECT * FROM model_versions WHERE id=? AND project_id=?", (model_id, project_id)
            ).fetchone()
            if not model:
                raise BusinessError(404, "模型版本不存在")
        path = self.root / "models" / f"{model['id']}.pt"
        if not path.exists():
            raise BusinessError(409, "模型文件缺失，请检查存储")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != model["sha256"]:
                raise BusinessError(409, "模型文件内容校验失败")
        return path

    def local(self, job_id: str) -> sqlite3.Row:
        with self.db.connect() as connection:
            return connection.execute(
                "SELECT * FROM training_tasks WHERE id=?", (job_id,)
            ).fetchone()

    def update(self, job_id: str, **fields: object) -> None:
        allowed = {
            "state",
            "error",
            "dataset_sha256",
            "remote_accepted",
            "epoch",
            "metrics_json",
            "evidence_json",
            "log_tail",
        }
        if not fields.keys() <= allowed:
            raise ValueError("Unsupported task fields")
        with self.db.connect(write=True) as connection:
            connection.execute(
                f"UPDATE training_tasks SET {','.join(key + '=?' for key in fields)},updated_at=? WHERE id=?",
                (*fields.values(), now(), job_id),
            )

    def dispatch(self, row: sqlite3.Row) -> pb.TrainingJob | None:
        with self.storage_lock:
            return self._dispatch(row)

    def _dispatch(self, row: sqlite3.Row) -> pb.TrainingJob | None:
        job_id = row["id"]
        # Version-scoped packages survive completed jobs; cache format is explicit.
        package = self.root / "packages" / f"v2-{row['dataset_id']}.zip"
        checksum = package.with_suffix(".sha256")
        self.update(job_id, state="preparing", error="", log_tail="正在校验数据集缓存…")
        sha = ""
        if package.exists() and checksum.exists():
            with package.open("rb") as stream:
                actual = hashlib.file_digest(stream, "sha256").hexdigest()
            if actual == checksum.read_text(encoding="ascii", errors="replace").strip():
                sha = actual
        if not sha:
            temporary = package.with_suffix(".part")
            last_progress = 0.0

            def cancelled() -> bool:
                return self.stop.is_set() or bool(self.local(job_id)["cancel_requested"])

            def progress(done: int, total: int) -> None:
                nonlocal last_progress
                timestamp = time.monotonic()
                if done in {0, total} or timestamp - last_progress >= 0.5:
                    self.update(job_id, log_tail=f"正在准备数据：{done}/{total} 张图片")
                    last_progress = timestamp

            try:
                with (
                    self.exporter.build(
                        row["project_id"], row["dataset_id"], cancelled=cancelled, progress=progress
                    ) as incoming,
                    temporary.open("wb") as output,
                ):
                    shutil.copyfileobj(incoming, output, 1024 * 1024)
                temporary.replace(package)
            except BusinessError:
                if cancelled():
                    return None
                raise
            finally:
                temporary.unlink(missing_ok=True)
            with package.open("rb") as stream:
                sha = hashlib.file_digest(stream, "sha256").hexdigest()
            checksum_tmp = checksum.with_suffix(".tmp")
            checksum_tmp.write_text(sha, encoding="ascii")
            checksum_tmp.replace(checksum)
        else:
            self.update(job_id, log_tail="数据集缓存校验通过，复用已准备的数据包。")
        package.touch()
        self.update(job_id, dataset_sha256=sha)
        # Bound reusable packages to 20 GiB, evicting least recently used versions.
        cached = sorted(package.parent.glob("v2-*.zip"), key=lambda path: path.stat().st_mtime)
        size = sum(path.stat().st_size for path in cached)
        for path in cached:
            if size <= 20 * 1024**3:
                break
            if path != package:
                size -= path.stat().st_size
                path.unlink()
                path.with_suffix(".sha256").unlink(missing_ok=True)
        if self.local(job_id)["cancel_requested"] or self.stop.is_set():
            return None
        row = self.local(job_id)
        self.update(job_id, state="transferring", error="")
        self.client.upload(package, row["dataset_sha256"])
        weights_sha = ""
        if row["base_model_id"]:
            path = self.model_file(row["project_id"], row["base_model_id"])
            with path.open("rb") as stream:
                weights_sha = hashlib.file_digest(stream, "sha256").hexdigest()
            self.client.upload(path, weights_sha)
        if self.local(job_id)["cancel_requested"] or self.stop.is_set():
            return None
        options = TrainingCreate.model_validate_json(row["options_json"])
        return self.client.submit(
            pb.TrainingSpec(
                id=job_id,
                dataset_sha256=row["dataset_sha256"],
                weights_sha256=weights_sha,
                preset=options.preset,
                epochs=options.epochs,
                image_size=options.image_size,
                batch=options.batch,
                device=options.device,
                seed=options.seed,
                workers=options.workers,
                amp=options.amp,
                image_cache=options.image_cache,
            )
        )

    def reconcile(self, job_id: str) -> None:
        row = self.local(job_id)
        remote: pb.TrainingJob | None
        try:
            remote = self.client.get(job_id, cancel=bool(row["cancel_requested"]))
        except grpc.RpcError as error:
            if error.code() != grpc.StatusCode.NOT_FOUND:
                raise
            if row["remote_accepted"]:
                raise BusinessError(
                    409, "训练端记录缺失，请检查训练端数据目录；未自动重新执行。"
                ) from error
            if row["cancel_requested"]:
                self.update(job_id, state="cancelled", error="")
                (self.root / "packages" / f"{job_id}.zip").unlink(missing_ok=True)
                return
            remote = self.dispatch(row)
            if remote is None:
                return
        if remote.state not in TERMINAL | {"queued", "running", "cancelling"}:
            raise BusinessError(502, "训练端返回未知任务状态")
        self.update(
            job_id,
            remote_accepted=1,
            state="collecting" if remote.state == "succeeded" else remote.state,
            epoch=remote.epoch,
            evidence_json=json.dumps(evidence(remote), allow_nan=False),
            metrics_json=json.dumps(dict(remote.metrics), allow_nan=False),
            error=remote.error,
            log_tail=remote.log_tail,
        )
        (self.root / "packages" / f"{job_id}.zip").unlink(missing_ok=True)
        if remote.state == "succeeded":
            destination = self.root / "models" / f"{job_id}.pt"
            self.client.download(remote, destination)
            with self.db.connect(write=True) as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO model_versions(id,project_id,dataset_id,name,sha256,size_bytes,metrics_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        job_id,
                        row["project_id"],
                        row["dataset_id"],
                        row["name"],
                        remote.artifact_sha256,
                        remote.artifact_size,
                        json.dumps(dict(remote.metrics)),
                        now(),
                    ),
                )
                connection.execute(
                    "UPDATE training_tasks SET state='succeeded',error='',updated_at=? WHERE id=?",
                    (now(), job_id),
                )

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                with self.db.connect() as connection:
                    pending = connection.execute(
                        "SELECT id FROM training_tasks WHERE state NOT IN ('succeeded','failed','cancelled','interrupted') ORDER BY created_at"
                    ).fetchall()
                for row in pending:
                    if self.stop.is_set():
                        break
                    try:
                        self.reconcile(row["id"])
                    except grpc.RpcError as error:
                        transient = error.code() in {
                            grpc.StatusCode.UNAVAILABLE,
                            grpc.StatusCode.DEADLINE_EXCEEDED,
                            grpc.StatusCode.RESOURCE_EXHAUSTED,
                            grpc.StatusCode.CANCELLED,
                        }
                        if transient:
                            self.update(
                                row["id"], error="训练服务暂时不可用或传输繁忙，正在自动重试。"
                            )
                        else:
                            self.update(
                                row["id"],
                                state="failed",
                                error=f"训练服务拒绝请求：{error.details()}",
                            )
                    except BusinessError as error:
                        self.update(row["id"], state="failed", error=error.message)
                    except (OSError, ValueError) as error:
                        # Keep completed remote work recoverable when local disk/network fails.
                        self.update(
                            row["id"],
                            error=f"数据准备或模型接收失败，将自动重试：{str(error)[:500]}",
                        )
            except Exception:
                logging.getLogger(__name__).exception("Training reconciliation failed")
            self.wake.wait(2)
            self.wake.clear()
