import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

import grpc
from ivistek_contracts.v1 import inference_pb2 as inference
from ivistek_inspection_rules import Box, ItemResult, evaluate, verdict
from ivistek_runtime.config import Deployment
from pydantic import ValidationError

from ..accounts.service import Actor
from ..projects.models import BusinessError
from ..training.service import TrainingService
from ..validation.client import InferenceClient
from ..validation.service import Validations
from .catalog import AppDraft, Catalog, Setup

MAX_FRAME = 1900 * 1024


class Predictor:
    def __init__(self, training: TrainingService, config: Deployment):
        self.training = training
        self.clients = {k: InferenceClient(v) for k, v in config.device_inference.items()}
        self.clients[""] = InferenceClient(config.targets()["inference"].endpoint)
        self.slots = {key: threading.Lock() for key in self.clients}
        self.verified: dict[str, tuple[Path, int, int]] = {}
        self.uploaded: set[tuple[str, str]] = set()
        self.stop = threading.Event()

    def close(self) -> None:
        self.stop.set()
        for client in self.clients.values():
            client.close()

    def predict(
        self, workspace: str, device: str, setup: Setup, content: bytes, deadline: float
    ) -> list[Box]:
        def cancelled() -> bool:
            return self.stop.is_set() or time.monotonic() >= deadline

        output: list[Box] = []
        sha = hashlib.sha256(content).hexdigest()
        for model in sorted(setup.definition.model_ids):
            target = device if model in setup.definition.device_model_ids else ""
            if model in setup.definition.device_model_ids and (
                not target or target not in self.clients
            ):
                raise BusinessError(409, "请选择已配置设备推理服务的设备")
            client = self.clients[target]
            lock = self.slots[target]
            if not lock.acquire(timeout=max(0, deadline - time.monotonic())):
                raise BusinessError(429, "推理服务繁忙，请重试")
            try:
                with self.training.db.connect() as conn:
                    row = conn.execute(
                        """SELECT m.*,t.options_json FROM model_versions m JOIN training_tasks t ON t.id=m.id
                           JOIN projects p ON p.id=m.project_id WHERE m.id=? AND p.workspace_id=?""",
                        (model, workspace),
                    ).fetchone()
                    if not row:
                        raise BusinessError(409, "已绑定的模型版本不可用")
                    classes = [c.name for c in Validations.categories(conn, row["dataset_id"])]
                cached = self.verified.get(model)
                stat = cached[0].stat() if cached else None
                if cached and stat and (stat.st_mtime_ns, stat.st_size) == cached[1:]:
                    weights = cached[0]
                else:
                    weights = self.training.model_file(row["project_id"], model)
                    stat = weights.stat()
                    self.verified[model] = (weights, stat.st_mtime_ns, stat.st_size)
                key = (target, row["sha256"])
                if key not in self.uploaded:
                    client.upload(weights, row["sha256"], cancelled)
                    self.uploaded.add(key)
                confidence = setup.definition.threshold(model)
                spec = inference.PredictSpec(
                    model_sha256=row["sha256"],
                    image_sha256=sha,
                    image_size_bytes=len(content),
                    confidence=confidence,
                    image_size=json.loads(row["options_json"]).get("image_size", 640),
                    device="auto",
                )
                try:
                    prediction = client.predict(content, spec, cancelled)
                except grpc.RpcError as error:
                    if error.code() != grpc.StatusCode.NOT_FOUND:
                        raise
                    self.uploaded.discard(key)
                    client.upload(weights, row["sha256"], cancelled)
                    prediction = client.predict(content, spec, cancelled)
                    self.uploaded.add(key)
                if prediction.limit_reached or len(prediction.detections) > 1000:
                    raise BusinessError(422, "检测框达到推理上限，本帧无法给出可靠数量")
                if (
                    list(prediction.names) != classes
                    or prediction.width == 0
                    or prediction.height == 0
                    or (prediction.source_image_sha256 and prediction.source_image_sha256 != sha)
                ):
                    raise BusinessError(409, "模型类别或画面尺寸与推理结果不匹配")
                output.extend(
                    Box(
                        model_id=model,
                        category=classes[d.class_index],
                        confidence=d.confidence,
                        x=d.x,
                        y=d.y,
                        width=d.width,
                        height=d.height,
                    )
                    for d in prediction.detections
                )
            except grpc.RpcError as error:
                if error.code() == grpc.StatusCode.INVALID_ARGUMENT:
                    raise BusinessError(422, "无法解码图片或模型输入无效") from None
                raise BusinessError(503, "推理未完成，请检查对应推理服务、引擎及模型") from None
            except InterruptedError:
                raise BusinessError(408, "推理超时或服务已停止") from None
            except (OSError, IndexError, ValidationError):
                raise BusinessError(409, "模型文件或推理结果无效") from None
            finally:
                lock.release()
        return output


class Sessions:
    def __init__(
        self, catalog: Catalog, predict: Callable[[str, str, Setup, bytes, float], list[Box]]
    ) -> None:
        self.catalog, self.db, self.predict = catalog, catalog.db, predict

    @staticmethod
    def row(conn: sqlite3.Connection, scope: str, identifier: str) -> sqlite3.Row:
        row = conn.execute(
            "SELECT * FROM inspection_cycles WHERE scope=? AND id=?", (scope, identifier)
        ).fetchone()
        if not row:
            raise BusinessError(404, "检测会话不存在或已过期")
        return row

    @staticmethod
    def response(row: sqlite3.Row) -> dict[str, object]:
        return {
            "request_id": row["id"],
            "version": row["version"],
            "frame": row["sequence"],
            "state": row["state"],
            **json.loads(row["result"]),
        }

    def open(
        self,
        workspace: str,
        device: str,
        scope: str,
        identifier: str,
        version: int,
        setup: Setup,
        *,
        actor: Actor | None = None,
    ) -> dict[str, object]:
        setup.calibrated()
        with self.db.connect(write=True) as conn:
            conn.execute("DELETE FROM inspection_cycles WHERE updated<?", (time.time() - 86400,))
            existing = conn.execute(
                "SELECT * FROM inspection_cycles WHERE scope=? AND id=?", (scope, identifier)
            ).fetchone()
            if existing:
                return self.response(existing)
            if actor is not None:
                if device:
                    self.catalog.device(conn, actor.workspace, device)
                self.catalog.validate(conn, actor, setup.definition)
            else:
                current = conn.execute(
                    """SELECT a.published,d.report FROM inspection_apps a JOIN inspection_devices d ON d.id=a.device_id
                       WHERE a.id=? AND d.id=? AND d.workspace_id=?""",
                    (scope, device, workspace),
                ).fetchone()
                if (
                    not current
                    or not current["published"]
                    or (
                        current["published"] != version
                        and json.loads(current["report"]).get("applied", {}).get(scope) != version
                    )
                ):
                    raise BusinessError(409, "应用发布已变更，请等待设备同步")
            conn.execute(
                "INSERT INTO inspection_cycles(scope,id,workspace_id,device,version,setup,updated) VALUES(?,?,?,?,?,?,?)",
                (
                    scope,
                    identifier,
                    workspace,
                    device,
                    version,
                    setup.model_dump_json(),
                    time.time(),
                ),
            )
            return self.response(self.row(conn, scope, identifier))

    def release(self, device: str, app: str, version: int) -> tuple[str, AppDraft]:
        with self.db.connect() as conn:
            row = conn.execute(
                """SELECT d.workspace_id,r.body FROM inspection_releases r JOIN inspection_apps a ON a.id=r.app_id
                JOIN inspection_devices d ON d.id=a.device_id WHERE d.id=? AND a.id=? AND r.version=?""",
                (device, app, version),
            ).fetchone()
            if not row:
                raise BusinessError(404, "应用发布版本不存在")
            return row["workspace_id"], AppDraft.model_validate_json(row["body"])

    def frame(
        self,
        scope: str,
        identifier: str,
        sequence: int,
        content: bytes,
        deadline: float,
        *,
        actor: Actor | None = None,
        last_frame: bool = False,
    ) -> dict[str, object]:
        if not 0 < len(content) <= MAX_FRAME:
            raise BusinessError(413, "图片为空或超过单帧传输上限")
        sha = hashlib.sha256(content).hexdigest()
        with self.db.connect() as conn:
            row = self.row(conn, scope, identifier)
            setup = Setup.model_validate_json(row["setup"])
            if actor is not None:
                self.catalog.require_access(conn, actor, setup.definition.model_ids)
        if sequence == row["sequence"] and sha == row["last_hash"]:
            return self.response(row)
        if row["state"] != "open" or sequence != row["sequence"] + 1:
            raise BusinessError(409, "会话已结束或帧序号不连续")
        boxes = (
            self.predict(row["workspace_id"], row["device"], setup, content, deadline)
            if setup.definition.model_ids
            else []
        )
        previous = [
            ItemResult.model_validate(item) for item in json.loads(row["result"]).get("items", [])
        ]
        try:
            items = evaluate(setup.definition, setup.regions, boxes, previous, sequence, content)
        except ValueError as error:
            raise BusinessError(422, str(error)) from None
        complete = setup.definition.mode == "single" or last_frame
        result = {
            "items": [i.model_dump() for i in items],
            "passed": verdict(setup.definition, items) if complete else None,
        }
        if scope.startswith("preview/"):
            conditions = list(setup.definition.conditions())
            result["boxes"] = [
                b.model_dump() | {"counted": any(b.counted(c, setup.regions) for c in conditions)}
                for b in boxes
            ]
        with self.db.connect(write=True) as conn:
            current = self.row(conn, scope, identifier)
            if sequence == current["sequence"] and sha == current["last_hash"]:
                return self.response(current)
            if current["state"] != "open" or current["sequence"] != sequence - 1:
                raise BusinessError(409, "本件的状态已经变化，请重试")
            frames = sorted({item.frame for item in items})
            if sequence in frames and not scope.startswith("preview/"):
                conn.execute(
                    "INSERT INTO inspection_evidence VALUES(?,?,?,?)",
                    (scope, identifier, sequence, content),
                )
                placeholders = ",".join("?" for _ in frames)
                conn.execute(
                    f"DELETE FROM inspection_evidence WHERE scope=? AND id=? AND sequence NOT IN ({placeholders})",
                    (scope, identifier, *frames),
                )
            conn.execute(
                "UPDATE inspection_cycles SET result=?,state=?,sequence=?,last_hash=?,updated=? WHERE scope=? AND id=?",
                (
                    json.dumps(result, ensure_ascii=False),
                    "finished" if complete else "open",
                    sequence,
                    sha,
                    time.time(),
                    scope,
                    identifier,
                ),
            )
            return self.response(self.row(conn, scope, identifier))

    def finish(
        self, scope: str, identifier: str, error: str = "", *, actor: Actor | None = None
    ) -> dict[str, object]:
        with self.db.connect(write=True) as conn:
            row = self.row(conn, scope, identifier)
            if actor is not None:
                self.catalog.require_access(
                    conn, actor, Setup.model_validate_json(row["setup"]).definition.model_ids
                )
            if row["state"] == "open":
                result = json.loads(row["result"])
                error = error or ("" if row["sequence"] else "本件没有成功处理的画面")
                result["passed"] = (
                    None
                    if error
                    else verdict(
                        Setup.model_validate_json(row["setup"]).definition,
                        [ItemResult.model_validate(i) for i in result["items"]],
                    )
                )
                result["error"] = error[:240]
                conn.execute(
                    "UPDATE inspection_cycles SET result=?,state=?,updated=? WHERE scope=? AND id=?",
                    (
                        json.dumps(result, ensure_ascii=False),
                        "failed" if error else "finished",
                        time.time(),
                        scope,
                        identifier,
                    ),
                )
            return self.response(self.row(conn, scope, identifier))
