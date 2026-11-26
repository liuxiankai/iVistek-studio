"""On-demand candidate boxes. Generation never writes annotation documents."""

import asyncio
import hashlib
import math
import threading
import time
from uuid import UUID, uuid4

import grpc
from fastapi import APIRouter, Request
from ivistek_contracts.v1 import inference_pb2 as pb
from pydantic import Field, model_validator

from ..data.storage import ImageFiles
from ..projects.models import BusinessError, Input
from ..projects.repository import require_project
from ..training.service import TrainingService
from ..validation.client import InferenceClient
from ..validation.service import Validations
from .service import Annotations, Box


class AssistanceInput(Input):
    model_id: UUID
    revision: int = Field(ge=0, strict=True)
    confidence: float = Field(default=0.25, ge=0.001, le=1, allow_inf_nan=False)
    image_size: int = Field(default=640, ge=64, le=1280, strict=True)
    device: str = Field(default="auto", pattern=r"^(auto|cpu|[0-9])$")

    @model_validator(mode="after")
    def size(self) -> "AssistanceInput":
        if self.image_size % 32:
            raise ValueError("输入尺寸必须是 32 的倍数")
        return self


def overlap(a: Box, b: Box) -> float:
    area = max(0, min(a.x + a.width, b.x + b.width) - max(a.x, b.x)) * max(
        0, min(a.y + a.height, b.y + b.height) - max(a.y, b.y)
    )
    return area / (a.width * a.height + b.width * b.height - area)


class Assistance:
    def __init__(
        self, training: TrainingService, files: ImageFiles, client: InferenceClient
    ) -> None:
        self.training, self.files, self.client = training, files, client
        self.db = training.db
        self.slot = threading.BoundedSemaphore(1)
        self.stop = threading.Event()

    def close(self) -> None:
        self.stop.set()
        self.client.close()

    def generate(
        self, project_id: str, image_id: str, values: AssistanceInput, cancel: threading.Event
    ) -> dict[str, object]:
        if not self.slot.acquire(blocking=False):
            raise BusinessError(429, "已有辅助标注正在处理，请稍后重试")
        deadline = time.monotonic() + 60
        operation_id = uuid4().hex

        def cancelled() -> bool:
            return cancel.is_set() or self.stop.is_set() or time.monotonic() >= deadline

        def check() -> None:
            if cancelled():
                raise BusinessError(408, "辅助标注已取消或超时，已有标注未改变")

        try:
            check()
            with self.db.connect(write=True) as connection:
                require_project(connection, project_id, editable=True)
                Annotations.require_image(connection, project_id, image_id)
                image = connection.execute(
                    "SELECT * FROM images WHERE id=?", (image_id,)
                ).fetchone()
                document = Annotations.document(connection, image_id)
                if document["revision"] != values.revision:
                    raise BusinessError(409, "标注已变化，请重新载入后生成候选框")
                model = connection.execute(
                    "SELECT * FROM model_versions WHERE id=? AND project_id=?",
                    (values.model_id.hex, project_id),
                ).fetchone()
                if not model:
                    raise BusinessError(404, "请选择本项目已完成的模型版本")
                categories = Validations.categories(connection, model["dataset_id"])
                current_ids = {
                    row[0]
                    for row in connection.execute(
                        "SELECT id FROM categories WHERE project_id=?", (project_id,)
                    )
                }
                if not categories or any(c.id not in current_ids for c in categories):
                    raise BusinessError(409, "模型类别与项目不匹配，请重新选择模型")
                if connection.execute(
                    "SELECT 1 FROM detection_sessions WHERE state IN ('loading','waiting','running') LIMIT 1"
                ).fetchone():
                    raise BusinessError(409, "当前有现场检测正在运行，请结束后再使用辅助标注")
                objects = document["objects"]
                assert isinstance(objects, list)
                existing = [Box.model_validate(box) for box in objects]
                connection.execute(
                    "INSERT INTO image_references VALUES (?,'assistance',?)",
                    (image_id, operation_id),
                )
            path = self.files.original(image_id)
            if (
                not path.is_file()
                or not 0 < path.stat().st_size == image["size_bytes"] <= 25 * 1024**2
            ):
                raise BusinessError(409, "原图缺失或大小变化，请检查图片存储")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != image["sha256"]:
                    raise BusinessError(409, "原图内容已变化，请重新导入")
            if not 0 < model["size_bytes"] <= 2 * 1024**3:
                raise BusinessError(409, "模型超出推理大小限制")
            model_path = self.training.model_file(project_id, model["id"])
            check()
            self.client.upload(model_path, model["sha256"], cancelled)
            check()
            prediction = self.client.predict(
                path,
                pb.PredictSpec(
                    model_sha256=model["sha256"],
                    image_sha256=image["sha256"],
                    image_size_bytes=image["size_bytes"],
                    confidence=values.confidence,
                    image_size=values.image_size,
                    device=values.device,
                ),
                cancelled,
            )
            check()
            if (
                list(prediction.names) != [c.name for c in categories]
                or (prediction.width, prediction.height) != (image["width"], image["height"])
                or len(prediction.detections) > 1000
                or not math.isfinite(prediction.elapsed_ms)
                or prediction.elapsed_ms < 0
            ):
                raise ValueError("prediction contract")
            candidates, skipped = [], 0
            accepted = list(existing)
            for detection in sorted(
                prediction.detections, key=lambda d: d.confidence, reverse=True
            ):
                if (
                    detection.class_index >= len(categories)
                    or not math.isfinite(detection.confidence)
                    or not 0 <= detection.confidence <= 1
                ):
                    raise ValueError("prediction class or confidence")
                # RPC coordinates use float32; tolerate rounding at the image edge only.
                if (
                    detection.x + detection.width > 1.000001
                    or detection.y + detection.height > 1.000001
                ):
                    raise ValueError("prediction bounds")
                box = Box(
                    id=uuid4(),
                    category_id=UUID(categories[detection.class_index].id),
                    x=detection.x,
                    y=detection.y,
                    width=min(detection.width, 1 - detection.x),
                    height=min(detection.height, 1 - detection.y),
                )
                if detection.confidence < values.confidence:
                    continue
                if any(
                    box.category_id == other.category_id and overlap(box, other) >= 0.8
                    for other in accepted
                ):
                    skipped += 1
                    continue
                accepted.append(box)
                candidates.append(
                    box.model_dump(mode="json") | {"confidence": detection.confidence}
                )
            with self.db.connect() as connection:
                require_project(connection, project_id, editable=True)
                Annotations.require_image(connection, project_id, image_id)
                if Annotations.document(connection, image_id)["revision"] != values.revision:
                    raise BusinessError(409, "生成期间标注已变化，候选框已丢弃，请重新载入")
                ids = {
                    r[0]
                    for r in connection.execute(
                        "SELECT id FROM categories WHERE project_id=?", (project_id,)
                    )
                }
                if any(c.id not in ids for c in categories):
                    raise BusinessError(409, "生成期间类别已变化，请重新载入")
            check()
            return {
                "image_id": image_id,
                "model_id": model["id"],
                "revision": values.revision,
                "width": image["width"],
                "height": image["height"],
                "candidates": candidates,
                "skipped": skipped,
                "limit_reached": prediction.limit_reached,
                "untrained_category_ids": sorted(ids - {c.id for c in categories}),
                "elapsed_ms": prediction.elapsed_ms,
            }
        except grpc.RpcError as error:
            check()
            if error.code() == grpc.StatusCode.RESOURCE_EXHAUSTED:
                raise BusinessError(429, "推理资源忙，请稍后重试辅助标注") from None
            raise BusinessError(503, "辅助标注推理失败，请检查模型引擎和运行状态后重试") from None
        except InterruptedError:
            raise BusinessError(408, "辅助标注已取消或超时，已有标注未改变") from None
        except (OSError, ValueError):
            raise BusinessError(409, "模型、图片或预测结果校验失败，已有标注未改变") from None
        finally:
            try:
                with self.db.connect(write=True) as connection:
                    connection.execute(
                        "DELETE FROM image_references WHERE owner_type='assistance' AND owner_id=?",
                        (operation_id,),
                    )
            finally:
                self.slot.release()


def assistance_routes(service: Assistance) -> APIRouter:
    router = APIRouter(prefix="/api/projects")

    @router.post("/{project_id}/images/{image_id}/annotation/suggestions")
    async def suggestions(
        project_id: UUID, image_id: UUID, values: AssistanceInput, request: Request
    ) -> dict[str, object]:
        cancel = threading.Event()
        work = asyncio.create_task(
            asyncio.to_thread(service.generate, project_id.hex, image_id.hex, values, cancel)
        )
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=0.1)
                if await request.is_disconnected():
                    cancel.set()
            return await work
        finally:
            cancel.set()
            if not work.done():
                # Consume completion even when the HTTP request is cancelled.
                work.add_done_callback(lambda task: None if task.cancelled() else task.exception())

    return router
