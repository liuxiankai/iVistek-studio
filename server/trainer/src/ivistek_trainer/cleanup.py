"""Training-owned cache lifecycle; model outputs and task records are always retained."""

import time
from collections.abc import Callable
from pathlib import Path

from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_runtime.file_cleanup import inspect_files, previous_result, remove_files

from .storage import TERMINAL, Spec, Store, TrainerError, digest_key, identifier


class TrainingStorage:
    def __init__(self, store: Store) -> None:
        self.store = store

    def resource(self, kind: str, key: str) -> tuple[list[Path], list[str], str, str]:
        if kind == "blob":
            digest_key(key)
            jobs = [
                j
                for j in self.store.jobs.values()
                if isinstance(j.spec, Spec) and j.spec.dataset_sha256 == key
            ]
            if not jobs:
                raise TrainerError("数据包没有可核对的训练记录，暂不支持清理")
            path = self.store.blob(key)
            reason = ""
            if any(j.state not in TERMINAL for j in jobs):
                reason = "数据包仍被排队或执行中的任务使用"
            if any(j.spec.weights_sha256 == key for j in self.store.jobs.values()):
                reason = "资源被用作模型权重，必须保留"
            if path.exists() and time.time() - path.stat().st_mtime < 3600:
                reason = "最近一小时上传或使用过的数据包暂不清理"
            return [path], [j.spec.id for j in jobs], "shared", reason
        if kind not in {"dataset", "outputs", "records"}:
            raise TrainerError("不支持的训练存储类型")
        job = self.store.get(key)
        folder = self.store.directory(key)
        if kind == "dataset":
            if not isinstance(job.spec, Spec):
                raise TrainerError("导出任务没有训练图片副本")
            reason = "" if job.state in TERMINAL else "任务尚未结束，解压图片仍需保留"
            return [folder / "dataset"], [key], job.state, reason
        if kind == "outputs":
            return (
                [folder / "output", folder / "model.onnx", folder / "source.pt"],
                [key],
                job.state,
                "模型权重及训练结果保留，不参与缓存清理",
            )
        return (
            [folder / "job.json", folder / "progress.json", folder / "training.log"],
            [key],
            job.state,
            "任务参数、指标和日志保留",
        )

    def item(self, kind: str, key: str, *, seconds: float = 3) -> pb.TrainingStorageItem:
        paths, jobs, state, reason = self.resource(kind, key)
        manifest = inspect_files(paths, seconds=seconds)
        if not manifest.complete:
            reason = "统计不完整或存在链接，不能清理；请稍后刷新"
        elif not manifest.files:
            reason = "文件不存在或已清理"
        return pb.TrainingStorageItem(
            kind=kind,
            key=key,
            job_ids=jobs[:200],
            bytes=manifest.size,
            complete=manifest.complete,
            cleanable=not reason,
            reason=reason or "已结束任务的可再生缓存，可清理",
            fingerprint=manifest.fingerprint if manifest.complete else "",
            state=state,
        )

    def inspect(self, ids: list[str]) -> pb.TrainingStorageReply:
        if not 1 <= len(ids) <= 10:
            raise TrainerError("每次最多检查 10 个训练任务")
        for key in ids:
            identifier(key)
        result = pb.TrainingStorageReply()
        started = time.monotonic()
        seen: set[tuple[str, str]] = set()
        with self.store.lock:
            for key in dict.fromkeys(ids):
                if key not in self.store.jobs:
                    result.items.add(
                        kind="records",
                        key=key,
                        job_ids=[key],
                        reason="训练端没有该任务记录，占用未知",
                        state="unknown",
                    )
                    continue
                job = self.store.jobs[key]
                resources = [("outputs", key), ("records", key)]
                if isinstance(job.spec, Spec):
                    resources = [("dataset", key), ("blob", job.spec.dataset_sha256), *resources]
                for kind, resource_key in resources:
                    if (kind, resource_key) in seen:
                        continue
                    seen.add((kind, resource_key))
                    remaining = max(0.0, 8 - (time.monotonic() - started))
                    result.items.append(self.item(kind, resource_key, seconds=min(3, remaining)))
        return result

    def clean(
        self, request: pb.TrainingStorageClean, active: Callable[[], bool]
    ) -> pb.TrainingStorageResult:
        identifier(request.request_id)
        digest_key(request.fingerprint)
        if request.kind not in {"dataset", "blob"}:
            raise TrainerError("仅支持清理训练图片副本和数据包缓存")
        identity = f"{request.kind}:{request.key}:{request.fingerprint}"
        journal = self.store.root / "storage-cleanups" / f"{request.request_id}.json"
        with self.store.lock:
            old = previous_result(journal, identity)
            if old is not None:
                return pb.TrainingStorageResult(
                    request_id=request.request_id,
                    released_bytes=int(str(old["released_bytes"])),
                    state=str(old["state"]),
                    reason=str(old["reason"]),
                )
            paths, _, _, reason = self.resource(request.kind, request.key)
            if reason:
                return pb.TrainingStorageResult(
                    request_id=request.request_id, state="blocked", reason=reason
                )
            manifest = inspect_files(paths)
            if not manifest.complete or manifest.fingerprint != request.fingerprint:
                return pb.TrainingStorageResult(
                    request_id=request.request_id,
                    state="changed",
                    reason="文件已变化或统计不完整，请刷新后重新确认",
                )
            result = remove_files(manifest, journal, identity, active)
            return pb.TrainingStorageResult(
                request_id=request.request_id,
                released_bytes=int(str(result["released_bytes"])),
                state=str(result["state"]),
                reason=str(result["reason"]),
            )
