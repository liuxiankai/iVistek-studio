"""Durable sequential evaluation; each image and its counters commit atomically."""

import hashlib
import json
import logging
import math
import sqlite3
import threading
from uuid import UUID

import grpc
from ivistek_contracts.v1 import inference_pb2 as pb

from ...infrastructure.database import Database
from ..datasets.models import SnapshotCategory, SnapshotImage
from ..datasets.service import Datasets
from ..projects.models import BusinessError, new_id, now
from ..projects.repository import require_project
from ..training.service import TrainingService
from .client import InferenceClient
from .matching import match, metrics
from .models import TERMINAL, ResultBox, ResultFilter, ValidationCreate
from .provenance import EVALUATOR, runtime


def summary(row: sqlite3.Row) -> dict[str, object]:
    context = json.loads(row["context_json"])
    counts = json.loads(row["counts_json"])
    categories = [
        category | metrics(**counts.get(category["id"], {"tp": 0, "fp": 0, "fn": 0}))
        for category in context["categories"]
    ]
    totals = {key: sum(item[key] for item in categories) for key in ("tp", "fp", "fn")}
    return {
        key: row[key]
        for key in (
            "id",
            "project_id",
            "model_id",
            "dataset_id",
            "name",
            "state",
            "total",
            "completed",
            "error",
            "created_at",
            "updated_at",
        )
    } | {
        "cancel_requested": bool(row["cancel_requested"]),
        "options": json.loads(row["options_json"]),
        "context": context,
        "report": metrics(**totals) | {"categories": categories},
    }


class Validations:
    def __init__(
        self, db: Database, datasets: Datasets, training: TrainingService, client: InferenceClient
    ) -> None:
        self.db, self.datasets, self.training, self.client = db, datasets, training, client
        self.stop, self.wake = threading.Event(), threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self.run, name="model-validation", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.client.close()
        self.wake.set()
        if self.thread:
            self.thread.join(15)

    @staticmethod
    def require(connection: sqlite3.Connection, project_id: str, run_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM validation_runs WHERE id=? AND project_id=?", (run_id, project_id)
        ).fetchone()
        if not row:
            raise BusinessError(404, "模型验证记录不存在")
        return row

    @staticmethod
    def categories(connection: sqlite3.Connection, dataset_id: str) -> list[SnapshotCategory]:
        return [
            SnapshotCategory.model_validate_json(row[0])
            for row in connection.execute(
                "SELECT snapshot_json FROM dataset_categories WHERE version_id=? ORDER BY class_index",
                (dataset_id,),
            )
        ]

    def create(self, project_id: str, values: ValidationCreate) -> dict[str, object]:
        serialized = values.model_dump_json()
        fingerprint = hashlib.sha256(serialized.encode()).hexdigest()
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            old = connection.execute(
                "SELECT * FROM validation_runs WHERE project_id=? AND request_id=?",
                (project_id, values.request_id.hex),
            ).fetchone()
            if old:
                if old["request_hash"] != fingerprint:
                    raise BusinessError(409, "相同请求不能更改验证参数")
                return summary(old)
            dataset = self.datasets.require_version(connection, project_id, values.dataset_id.hex)
            if values.threshold_source_id:
                source = self.require(connection, project_id, values.threshold_source_id.hex)
                original = ValidationCreate.model_validate_json(source["options_json"])
                if source["state"] != "succeeded" or source["completed"] != source["total"]:
                    raise BusinessError(409, "阈值分析需从完整成功的验证报告开始")
                if original.threshold_source_id:
                    raise BusinessError(409, "请使用阈值分析的原始报告作为来源")
                if any(
                    getattr(values, key) != getattr(original, key)
                    for key in (
                        "model_id",
                        "dataset_id",
                        "split",
                        "match_iou",
                        "image_size",
                        "device",
                    )
                ):
                    raise BusinessError(409, "阈值分析只能更改置信度，不能更改模型、数据或其他参数")
            if values.comparison_base_id:
                baseline = self.require(connection, project_id, values.comparison_base_id.hex)
                original = ValidationCreate.model_validate_json(baseline["options_json"])
                if baseline["state"] != "succeeded" or baseline["completed"] != baseline["total"]:
                    raise BusinessError(409, "基准验证尚未完整完成")
                if any(
                    getattr(values, key) != getattr(original, key)
                    for key in ("dataset_id", "split", "confidence", "match_iou", "image_size")
                ):
                    raise BusinessError(409, "同条件验证不能更改基准数据、阈值或输入尺寸")
            model = connection.execute(
                "SELECT * FROM model_versions WHERE id=? AND project_id=?",
                (values.model_id.hex, project_id),
            ).fetchone()
            if not model:
                raise BusinessError(404, "模型版本不存在或不属于当前项目")
            model_categories = self.categories(connection, model["dataset_id"])
            eval_categories = self.categories(connection, values.dataset_id.hex)
            if {c.id for c in eval_categories} - {c.id for c in model_categories}:
                raise BusinessError(
                    409, "验证数据集包含此模型未训练的类别，请选择类别匹配的数据集或训练新模型"
                )
            total = connection.execute(
                "SELECT count(*) FROM dataset_images WHERE version_id=? AND split=?",
                (values.dataset_id.hex, values.split),
            ).fetchone()[0]
            if not total:
                raise BusinessError(409, "所选划分没有图片，请选择验证集或创建含测试集的数据集版本")
            active = connection.execute(
                "SELECT count(*) FROM validation_runs WHERE state NOT IN ('succeeded','failed','cancelled')"
            ).fetchone()[0]
            if active >= 100:
                raise BusinessError(429, "验证队列已满，请等待任务完成")
            # Include all fine-tuning ancestors, not only the last round's training split.
            overlap = connection.execute(
                "WITH RECURSIVE lineage(id,dataset_id) AS (SELECT id,dataset_id FROM model_versions WHERE id=? UNION SELECT m.id,m.dataset_id FROM lineage l JOIN training_tasks t ON t.id=l.id JOIN model_versions m ON m.id=t.base_model_id) SELECT count(*) FROM dataset_images e WHERE e.version_id=? AND e.split=? AND EXISTS (SELECT 1 FROM lineage l JOIN dataset_images t ON t.version_id=l.dataset_id WHERE t.split='train' AND t.source_group=e.source_group)",
                (model["id"], values.dataset_id.hex, values.split),
            ).fetchone()[0]
            context = {
                "evaluator": EVALUATOR,
                "model_name": model["name"],
                "model_sha256": model["sha256"],
                "dataset_name": dataset["name"],
                "dataset_fingerprint": dataset["fingerprint"],
                "categories": [c.model_dump() for c in model_categories],
                "training_overlap": overlap,
                "warnings": [
                    f"所选图片中有 {overlap} 张与模型本轮或历史训练数据同源，效果可能偏高。"
                ]
                if overlap
                else [],
            }
            run_id, timestamp = new_id(), now()
            connection.execute(
                "INSERT INTO validation_runs(id,project_id,model_id,dataset_id,name,request_id,request_hash,options_json,context_json,state,total,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    project_id,
                    model["id"],
                    dataset["id"],
                    values.name,
                    values.request_id.hex,
                    fingerprint,
                    serialized,
                    json.dumps(context, ensure_ascii=False),
                    "queued",
                    total,
                    timestamp,
                    timestamp,
                ),
            )
            result = summary(self.require(connection, project_id, run_id))
        self.wake.set()
        return result

    def get(self, project_id: str, run_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            return summary(self.require(connection, project_id, run_id))

    def list(
        self, project_id: str, page: int, page_size: int = 20, *, completed_model: str | None = None
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            scope = " FROM validation_runs WHERE project_id=?"
            args = [project_id]
            if completed_model:
                scope += " AND model_id=? AND state='succeeded' AND completed=total"
                args.append(completed_model)
            total = connection.execute("SELECT count(*)" + scope, args).fetchone()[0]
            rows = connection.execute(
                "SELECT *" + scope + " ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (*args, page_size, (page - 1) * page_size),
            )
            return {
                "items": [summary(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }

    def cancel(self, project_id: str, run_id: str) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            row = self.require(connection, project_id, run_id)
            if row["state"] not in TERMINAL:
                connection.execute(
                    "UPDATE validation_runs SET cancel_requested=1,updated_at=? WHERE id=?",
                    (now(), run_id),
                )
        self.wake.set()
        return self.get(project_id, run_id)

    def results(
        self,
        project_id: str,
        run_id: str,
        page: int,
        kind: ResultFilter,
        category: UUID | None,
        page_size: int = 24,
    ) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require(connection, project_id, run_id)
            conditions = ["run_id=?"]
            params: list[object] = [run_id]
            expression = {
                "all": "1",
                "problems": "(fp>0 OR fn>0)",
                "false_positive": "fp>0",
                "false_negative": "fn>0",
            }[kind]
            conditions.append(expression)
            if category:
                category_expression = {
                    "all": "1",
                    "problems": "(json_extract(c.value,'$.fp')>0 OR json_extract(c.value,'$.fn')>0)",
                    "false_positive": "json_extract(c.value,'$.fp')>0",
                    "false_negative": "json_extract(c.value,'$.fn')>0",
                }[kind]
                conditions.append(
                    f"EXISTS (SELECT 1 FROM json_each(result_json,'$.counts') c WHERE c.key=? AND {category_expression})"
                )
                params.append(category.hex)
            where = " AND ".join(conditions)
            total = connection.execute(
                f"SELECT count(*) FROM validation_results WHERE {where}", params
            ).fetchone()[0]
            rows = connection.execute(
                f"SELECT * FROM validation_results WHERE {where} ORDER BY image_id LIMIT ? OFFSET ?",
                (*params, page_size, (page - 1) * page_size),
            )
            items = []
            for row in rows:
                result = json.loads(row["result_json"])
                items.append(
                    {
                        "image_id": row["image_id"],
                        "filename": result["filename"],
                        "tp": row["tp"],
                        "fp": row["fp"],
                        "fn": row["fn"],
                        **({"category_counts": result["counts"][category.hex]} if category else {}),
                        "limit_reached": result["limit_reached"],
                    }
                )
            return {"items": items, "total": total, "page": page, "page_size": page_size}

    def result(self, project_id: str, run_id: str, image_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            self.require(connection, project_id, run_id)
            row = connection.execute(
                "SELECT result_json FROM validation_results WHERE run_id=? AND image_id=?",
                (run_id, image_id),
            ).fetchone()
            if not row:
                raise BusinessError(404, "此图片尚无验证结果")
            return json.loads(row[0])

    def cancelled(self, run_id: str) -> bool:
        if self.stop.is_set():
            return True
        with self.db.connect() as connection:
            return bool(
                connection.execute(
                    "SELECT cancel_requested FROM validation_runs WHERE id=?", (run_id,)
                ).fetchone()[0]
            )

    def state(self, run_id: str, state: str, error: str = "") -> None:
        with self.db.connect(write=True) as connection:
            connection.execute(
                "UPDATE validation_runs SET state=CASE WHEN cancel_requested=1 THEN 'cancelled' ELSE ? END,error=?,updated_at=? WHERE id=?",
                (state, error[:1000], now(), run_id),
            )

    def evaluate(self, row: sqlite3.Row) -> None:
        run_id = row["id"]
        if self.cancelled(run_id):
            if not self.stop.is_set():
                self.state(run_id, "cancelled")
            return
        options = ValidationCreate.model_validate_json(row["options_json"])
        context = json.loads(row["context_json"])
        categories = [SnapshotCategory.model_validate(item) for item in context["categories"]]
        self.state(run_id, "running")
        self.client.upload(
            self.training.model_file(row["project_id"], row["model_id"]),
            context["model_sha256"],
            lambda: self.cancelled(run_id),
        )
        with self.db.connect() as connection:
            pending = connection.execute(
                "SELECT image_id FROM dataset_images WHERE version_id=? AND split=? AND image_id NOT IN (SELECT image_id FROM validation_results WHERE run_id=?) ORDER BY image_id",
                (row["dataset_id"], options.split, run_id),
            ).fetchall()
        for image_row in pending:
            if self.cancelled(run_id):
                raise InterruptedError("验证已停止")
            with self.db.connect() as connection:
                snapshot = connection.execute(
                    "SELECT snapshot_json FROM dataset_images WHERE version_id=? AND image_id=?",
                    (row["dataset_id"], image_row[0]),
                ).fetchone()[0]
            image = SnapshotImage.model_validate_json(snapshot)
            path = self.datasets.files.original(image.id)
            if not path.is_file() or path.stat().st_size != image.size_bytes:
                raise ValueError(f"图片缺失或大小改变：{image.filename}")
            prediction = self.client.predict(
                path,
                pb.PredictSpec(
                    model_sha256=context["model_sha256"],
                    image_sha256=image.sha256,
                    image_size_bytes=image.size_bytes,
                    confidence=options.confidence,
                    image_size=options.image_size,
                    device=options.device,
                ),
                lambda: self.cancelled(run_id),
            )
            observed_runtime = runtime(prediction.runtime)
            if list(prediction.names) != [c.name for c in categories]:
                raise ValueError("模型的实际类别与训练版本不一致，已停止统计")
            if (prediction.width, prediction.height) != (image.width, image.height):
                raise ValueError("推理图片方向或尺寸与数据集不一致")
            if (
                len(prediction.detections) > 1000
                or not math.isfinite(prediction.elapsed_ms)
                or prediction.elapsed_ms < 0
            ):
                raise ValueError("推理服务返回的结果无效")
            truth = [
                ResultBox(
                    id=b.id.hex,
                    category_id=b.category_id.hex,
                    x=b.x,
                    y=b.y,
                    width=b.width,
                    height=b.height,
                )
                for b in image.objects
            ]
            predictions = []
            for index, box in enumerate(prediction.detections):
                if box.class_index >= len(categories) or box.confidence < options.confidence:
                    raise ValueError("推理结果的类别或置信度无效")
                predictions.append(
                    ResultBox(
                        id=str(index),
                        category_id=categories[box.class_index].id,
                        confidence=box.confidence,
                        x=box.x,
                        y=box.y,
                        width=box.width,
                        height=box.height,
                    )
                )
            counts = match(truth, predictions, options.match_iou)
            result = {
                "image_id": image.id,
                "filename": image.filename,
                "width": image.width,
                "height": image.height,
                "truth": [b.model_dump() for b in truth],
                "predictions": [b.model_dump() for b in predictions],
                "counts": counts,
                "elapsed_ms": prediction.elapsed_ms,
                "limit_reached": prediction.limit_reached,
            }
            with self.db.connect(write=True) as connection:
                current = self.require(connection, row["project_id"], run_id)
                if current["cancel_requested"] or self.stop.is_set():
                    raise InterruptedError("验证已停止")
                frozen_context = json.loads(current["context_json"])
                if current["completed"] and frozen_context.get("evaluator") != EVALUATOR:
                    raise ValueError("验证匹配算法版本改变或未记录，已停止；请重新创建验证")
                if current["completed"] and frozen_context.get("runtime", {}) != observed_runtime:
                    raise ValueError(
                        "验证执行中推理环境或图像处理版本改变，已停止以避免混合口径；请重新创建验证"
                    )
                if not current["completed"]:
                    frozen_context["evaluator"] = EVALUATOR
                    frozen_context["runtime"] = observed_runtime
                    connection.execute(
                        "UPDATE validation_runs SET context_json=? WHERE id=?",
                        (json.dumps(frozen_context, ensure_ascii=False), run_id),
                    )
                totals = {key: sum(c[key] for c in counts.values()) for key in ("tp", "fp", "fn")}
                inserted = connection.execute(
                    "INSERT OR IGNORE INTO validation_results(run_id,image_id,tp,fp,fn,result_json) VALUES (?,?,?,?,?,?)",
                    (
                        run_id,
                        image.id,
                        totals["tp"],
                        totals["fp"],
                        totals["fn"],
                        json.dumps(result, ensure_ascii=False, allow_nan=False),
                    ),
                ).rowcount
                if inserted:
                    frozen_context["limited_images"] = frozen_context.get(
                        "limited_images", 0
                    ) + int(prediction.limit_reached)
                    accumulated = json.loads(current["counts_json"])
                    for category_id, count in counts.items():
                        target = accumulated.setdefault(category_id, {"tp": 0, "fp": 0, "fn": 0})
                        for key, value in count.items():
                            target[key] += value
                    connection.execute(
                        "UPDATE validation_runs SET completed=completed+1,counts_json=?,context_json=?,error='',updated_at=? WHERE id=?",
                        (
                            json.dumps(accumulated),
                            json.dumps(frozen_context, ensure_ascii=False),
                            now(),
                            run_id,
                        ),
                    )
        self.state(run_id, "succeeded")

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                with self.db.connect() as connection:
                    pending = connection.execute(
                        "SELECT * FROM validation_runs WHERE state NOT IN ('succeeded','failed','cancelled') ORDER BY created_at"
                    ).fetchall()
                for row in pending:
                    if self.stop.is_set():
                        break
                    try:
                        self.evaluate(row)
                    except (InterruptedError, grpc.FutureCancelledError):
                        if not self.stop.is_set():
                            self.state(row["id"], "cancelled")
                    except grpc.RpcError as error:
                        if self.stop.is_set():
                            break
                        if error.code() in {
                            grpc.StatusCode.UNAVAILABLE,
                            grpc.StatusCode.RESOURCE_EXHAUSTED,
                        }:
                            self.state(
                                row["id"],
                                "queued",
                                "推理服务暂时不可用或繁忙，将从已完成图片处自动重试。",
                            )
                        else:
                            self.state(row["id"], "failed", f"推理失败：{error.details()}")
                    except (BusinessError, OSError, ValueError) as error:
                        self.state(row["id"], "failed", str(error))
                    except Exception:
                        logging.getLogger(__name__).exception("Validation task failed")
                        self.state(
                            row["id"], "failed", "验证执行异常，请检查服务日志后重新创建验证。"
                        )
            except Exception:
                logging.getLogger(__name__).exception("Validation queue unavailable")
            self.wake.wait(2)
            self.wake.clear()
