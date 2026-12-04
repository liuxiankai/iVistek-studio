"""Project-aware storage views and explicit cleanup of regenerable training resources."""

import time
from pathlib import Path
from typing import Literal
from uuid import UUID

import grpc
from fastapi import APIRouter, Query
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_contracts.v1.training_pb2_grpc import TrainingStub
from ivistek_runtime.file_cleanup import inspect_files, previous_result, remove_files
from ivistek_runtime.rpc import credentials
from pydantic import Field

from ..projects.models import BusinessError, Input
from .models import TERMINAL
from .service import TrainingService


class CleanSelection(Input):
    request_id: UUID
    source: Literal["platform", "trainer"]
    kind: Literal["package", "dataset", "blob"]
    key: str = Field(pattern=r"^(?:[a-f0-9]{32}|[a-f0-9]{64})$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")


class TrainingStorage:
    def __init__(self, training: TrainingService) -> None:
        self.training = training

    def tasks(self) -> list[dict[str, object]]:
        with self.training.db.connect() as connection:
            return [
                dict(row)
                for row in connection.execute(
                    "SELECT t.id,t.name,t.project_id,p.name AS project_name,t.dataset_id,d.name AS dataset_name,"
                    "t.dataset_sha256,t.state FROM training_tasks t JOIN projects p ON p.id=t.project_id "
                    "JOIN dataset_versions d ON d.id=t.dataset_id ORDER BY t.created_at DESC,t.id"
                )
            ]

    def package_paths(self, key: str) -> list[Path]:
        key = UUID(key).hex
        package = self.training.root / "packages" / f"v2-{key}.zip"
        return [package, package.with_suffix(".sha256")]

    def overview(self, page: int, task_id: str | None = None) -> dict[str, object]:
        tasks = self.tasks()
        if task_id is not None:
            current = [task for task in tasks if task["id"] == task_id]
            if not current:
                raise BusinessError(404, "训练任务不存在，无法查询缓存")
            page = 1
        else:
            current = tasks[(page - 1) * 10 : page * 10]
        items: list[dict[str, object]] = []
        known = {str(task["id"]): task for task in tasks}
        remote_state = "available"
        if current:
            try:
                with self.training.client.connection() as channel:
                    reply = TrainingStub(channel).InspectStorage(
                        pb.TrainingStorageRequest(job_ids=[str(task["id"]) for task in current]),
                        timeout=12,
                        metadata=credentials(self.training.client.endpoint),
                    )
                for item in reply.items:
                    active = any(
                        task["state"] not in TERMINAL
                        and (
                            task["id"] == item.key
                            or (item.kind == "blob" and task["dataset_sha256"] == item.key)
                        )
                        for task in tasks
                    )
                    items.append(
                        {
                            "source": "trainer",
                            "kind": item.kind,
                            "key": item.key,
                            "bytes": item.bytes if item.complete else None,
                            "complete": item.complete,
                            "cleanable": item.cleanable and not active,
                            "reason": "平台任务仍在执行或接收结果，暂不清理"
                            if active and item.kind in {"dataset", "blob"}
                            else item.reason,
                            "fingerprint": item.fingerprint,
                            "state": item.state,
                            "tasks": [
                                known.get(
                                    key, {"id": key, "name": "其他平台任务", "state": "unknown"}
                                )
                                for key in item.job_ids
                            ],
                        }
                    )
            except (grpc.RpcError, OSError, ValueError):
                remote_state = "unknown"
        if self.training.storage_lock.acquire(blocking=False):
            try:
                for key in dict.fromkeys(str(task["dataset_id"]) for task in current):
                    linked = [task for task in tasks if task["dataset_id"] == key]
                    manifest = inspect_files(self.package_paths(key))
                    reason = ""
                    if not manifest.complete:
                        reason = "文件不可读取或包含链接，不能清理"
                    elif not manifest.files:
                        reason = "文件不存在或已清理"
                    elif any(task["state"] not in TERMINAL for task in linked):
                        reason = "关联训练尚未结束，暂不清理"
                    items.append(
                        {
                            "source": "platform",
                            "kind": "package",
                            "key": key,
                            "bytes": manifest.size if manifest.complete else None,
                            "complete": manifest.complete,
                            "cleanable": not reason,
                            "reason": reason or "可从数据集版本重新生成，下次训练准备时间会增加",
                            "fingerprint": manifest.fingerprint,
                            "state": "cached",
                            "tasks": linked,
                        }
                    )
            finally:
                self.training.storage_lock.release()
        else:
            items.append(
                {
                    "source": "platform",
                    "kind": "package",
                    "key": "busy",
                    "bytes": None,
                    "complete": False,
                    "cleanable": False,
                    "reason": "正在准备或传输数据包，请稍后刷新",
                    "fingerprint": "",
                    "state": "busy",
                    "tasks": [],
                }
            )
        return {
            "items": items,
            "tasks": current,
            "total": len(current) if task_id is not None else len(tasks),
            "page": page,
            "page_size": 10,
            "trainer_state": remote_state,
        }

    def clean(self, values: CleanSelection) -> dict[str, object]:
        if not self.training.storage_lock.acquire(blocking=False):
            raise BusinessError(409, "正在准备或传输数据包，请稍后重试")
        try:
            tasks = self.tasks()
            if values.source == "platform":
                if values.kind != "package" or len(values.key) != 32:
                    raise BusinessError(422, "平台仅支持按数据集版本清理数据包缓存")
                linked = [task for task in tasks if task["dataset_id"] == values.key]
            elif values.kind == "dataset":
                linked = [task for task in tasks if task["id"] == values.key]
            elif values.kind == "blob":
                linked = [task for task in tasks if task["dataset_sha256"] == values.key]
            else:
                raise BusinessError(422, "不支持的训练端清理类型")
            if not linked:
                raise BusinessError(404, "未找到关联训练任务，不能清理")
            if any(task["state"] not in TERMINAL for task in linked):
                raise BusinessError(409, "关联训练尚未结束，请刷新后重试")
            if values.source == "trainer":
                try:
                    with self.training.client.connection() as channel:
                        result = TrainingStub(channel).CleanStorage(
                            pb.TrainingStorageClean(
                                request_id=values.request_id.hex,
                                kind=values.kind,
                                key=values.key,
                                fingerprint=values.fingerprint,
                            ),
                            timeout=30,
                            metadata=credentials(self.training.client.endpoint),
                        )
                    return {
                        "request_id": result.request_id,
                        "state": result.state,
                        "released_bytes": result.released_bytes,
                        "reason": result.reason,
                    }
                except grpc.RpcError as error:
                    if error.code() == grpc.StatusCode.INVALID_ARGUMENT:
                        raise BusinessError(
                            409, "清理请求与原记录不一致，请刷新后重新确认"
                        ) from error
                    raise BusinessError(
                        503, "训练端清理结果暂不可确认，请保留本次选择重试"
                    ) from error
            identity = f"package:{values.key}:{values.fingerprint}"
            journal = self.training.root / "storage-cleanups" / f"{values.request_id.hex}.json"
            old = previous_result(journal, identity)
            if old is not None:
                return old
            # Serialize with task creation as well as dispatch; recheck inside the write transaction.
            with self.training.db.connect(write=True) as connection:
                active = connection.execute(
                    "SELECT 1 FROM training_tasks WHERE dataset_id=? AND state NOT IN ('succeeded','failed','cancelled','interrupted')",
                    (values.key,),
                ).fetchone()
                if active:
                    raise BusinessError(409, "关联训练尚未结束，请刷新后重试")
                manifest = inspect_files(self.package_paths(values.key))
                if not manifest.complete or manifest.fingerprint != values.fingerprint:
                    raise BusinessError(409, "文件已变化或不可读取，请刷新后重新确认")
                deadline = time.monotonic() + 20
                return remove_files(
                    manifest, journal, identity, lambda: time.monotonic() < deadline
                )
        except ValueError as error:
            raise BusinessError(409, str(error)) from error
        finally:
            self.training.storage_lock.release()


def training_storage_routes(training: TrainingService) -> APIRouter:
    router = APIRouter(prefix="/api/storage/training")
    storage = TrainingStorage(training)

    @router.get("")
    def overview(page: int = Query(1, ge=1), task: UUID | None = None) -> dict[str, object]:
        return storage.overview(page, task.hex if task else None)

    @router.post("/clean")
    def clean(values: CleanSelection) -> dict[str, object]:
        return storage.clean(values)

    return router
