"""Authenticated streaming resource transport and a single-slot training queue."""

import hashlib
import importlib.metadata
import io
import logging
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

import grpc
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_contracts.v1 import training_pb2_grpc as rpc
from ivistek_runtime.config import Node
from ivistek_runtime.execution import worker_command
from ivistek_runtime.rpc import authenticate
from pydantic import ValidationError

from .cleanup import TrainingStorage
from .history import Progress
from .processes import stop_process_tree
from .storage import (
    MAX_BYTES,
    TERMINAL,
    ExportSpec,
    Job,
    Spec,
    Store,
    TrainerError,
    artifact_path,
    digest,
)

LOG_LIMIT = 1024 * 1024


def engine_info() -> pb.TrainingInfo:
    try:
        version = importlib.metadata.version("ultralytics")
        importlib.metadata.version("torch")
    except importlib.metadata.PackageNotFoundError:
        return pb.TrainingInfo(
            installed=False,
            message="尚未安装训练引擎，请在服务端启用 training 依赖后重启训练服务。",
        )
    return pb.TrainingInfo(
        installed=True,
        engine_version=version,
        message="训练引擎已安装；设备与权重将在任务执行时检查。",
    )


class Training(rpc.TrainingServicer):
    def __init__(self, node: Node) -> None:
        self.node = node
        self.store = Store(node.data_dir)
        self.storage = TrainingStorage(self.store)
        self.token = node.endpoint.token()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.upload_slot = threading.BoundedSemaphore(1)
        self.thread: threading.Thread | None = None
        self.log_lock = threading.Lock()

    def start(self, *, prepared: bool = False) -> None:
        if not prepared:
            self.store.prepare()
        self.thread = threading.Thread(target=self.run, name="training-queue", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(15)

    def auth(self, context: grpc.ServicerContext) -> None:
        authenticate(
            context, self.token, tuple(self.node.allowed_peers) if self.node.endpoint.tls else ()
        )

    def Info(self, request: pb.TrainingEmpty, context: grpc.ServicerContext) -> pb.TrainingInfo:
        self.auth(context)
        return engine_info()

    def HasBlob(self, request: pb.BlobKey, context: grpc.ServicerContext) -> pb.BlobPresence:
        self.auth(context)
        try:
            with self.store.lock:
                path = self.store.blob(request.sha256)
                exists = path.is_file()
                if exists:
                    path.touch()  # Reserve recently reused resources across the upload/submit gap.
                return pb.BlobPresence(exists=exists)
        except TrainerError as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except OSError:
            context.abort(grpc.StatusCode.UNAVAILABLE, "训练资源暂不可读取或保留，请稍后重试")

    def Upload(
        self, request_iterator: Iterator[pb.BlobChunk], context: grpc.ServicerContext
    ) -> pb.BlobKey:
        self.auth(context)
        if not self.upload_slot.acquire(blocking=False):
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "已有资源正在传输，请稍后重试")
        temporary: Path | None = None
        try:
            header = next(request_iterator, None)
            if header is None or header.data or not 0 < header.size <= MAX_BYTES:
                raise TrainerError("资源头或大小无效")
            destination = self.store.blob(header.sha256)
            with self.store.lock:
                if destination.exists():
                    destination.touch()
                    return pb.BlobKey(sha256=header.sha256)
            checksum = hashlib.sha256()
            received = 0
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                temporary = Path(output.name)
                for chunk in request_iterator:
                    if not context.is_active():
                        raise TrainerError("资源传输已取消")
                    if chunk.sha256 or chunk.size or len(chunk.data) > 1024 * 1024:
                        raise TrainerError("资源分块无效")
                    received += len(chunk.data)
                    if received > header.size:
                        raise TrainerError("资源超过声明大小")
                    checksum.update(chunk.data)
                    output.write(chunk.data)
            if received != header.size or checksum.hexdigest() != header.sha256:
                raise TrainerError("资源大小或内容校验失败")
            with self.store.lock:
                temporary.replace(destination)
                destination.touch()
            return pb.BlobKey(sha256=header.sha256)
        except TrainerError as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except OSError:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "训练端存储不可用")
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
            self.upload_slot.release()

    def InspectStorage(
        self, request: pb.TrainingStorageRequest, context: grpc.ServicerContext
    ) -> pb.TrainingStorageReply:
        self.auth(context)
        try:
            return self.storage.inspect(list(request.job_ids))
        except (TrainerError, ValueError) as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except OSError:
            context.abort(grpc.StatusCode.UNAVAILABLE, "训练存储暂不可读取")

    def CleanStorage(
        self, request: pb.TrainingStorageClean, context: grpc.ServicerContext
    ) -> pb.TrainingStorageResult:
        self.auth(context)
        if not self.upload_slot.acquire(blocking=False):
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "资源传输中，请稍后清理")
        try:
            return self.storage.clean(request, context.is_active)
        except (TrainerError, ValueError) as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except OSError:
            context.abort(grpc.StatusCode.UNAVAILABLE, "清理结果暂不可确认，请使用原请求重试")
        finally:
            self.upload_slot.release()

    def reply(self, job: Job) -> pb.TrainingJob:
        log = self.store.directory(job.spec.id) / "training.log"
        with self.log_lock:
            if log.exists():
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 32000))
                    tail = stream.read().decode("utf-8", errors="replace")
                    tail = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", tail).replace("\r", "\n")
            else:
                tail = ""
        return pb.TrainingJob(
            id=job.spec.id,
            state=job.state,
            epoch=job.epoch,
            epochs=job.spec.epochs if isinstance(job.spec, Spec) else 0,
            metrics=job.metrics,
            error=job.error,
            log_tail=tail,
            artifact_sha256=job.artifact_sha256,
            artifact_size=job.artifact_size,
            history=[pb.TrainingEpoch(**item.model_dump()) for item in job.progress.history],
            best_epoch=job.progress.best_epoch,
            runtime=job.progress.runtime,
            final_evaluated=job.progress.final_evaluated,
        )

    def Submit(self, request: pb.TrainingSpec, context: grpc.ServicerContext) -> pb.TrainingJob:
        self.auth(context)
        try:
            spec = Spec(
                **{
                    field.name: getattr(request, field.name)
                    for field in request.DESCRIPTOR.fields
                    if not field.has_presence or request.HasField(field.name)
                }
            )
            job = self.store.submit(spec)
            self.wake.set()
            return self.reply(job)
        except (TrainerError, ValidationError) as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))

    def SubmitExport(
        self, request: pb.OnnxExportSpec, context: grpc.ServicerContext
    ) -> pb.TrainingJob:
        self.auth(context)
        try:
            spec = ExportSpec(
                id=request.id,
                weights_sha256=request.weights_sha256,
                image_size=request.image_size,
                dynamic=request.dynamic,
            )
            job = self.store.submit(spec)
            self.wake.set()
            return self.reply(job)
        except (TrainerError, ValidationError) as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))

    def Get(self, request: pb.JobKey, context: grpc.ServicerContext) -> pb.TrainingJob:
        self.auth(context)
        try:
            return self.reply(self.store.get(request.id))
        except TrainerError as error:
            context.abort(grpc.StatusCode.NOT_FOUND, str(error))

    def Cancel(self, request: pb.JobKey, context: grpc.ServicerContext) -> pb.TrainingJob:
        self.auth(context)
        try:
            with self.store.lock:
                job = self.store.get(request.id)
                if job.state not in TERMINAL:
                    job.state = "cancelled" if job.state == "queued" else "cancelling"
                    self.store.save(job)
            self.wake.set()
            return self.reply(job)
        except TrainerError as error:
            context.abort(grpc.StatusCode.NOT_FOUND, str(error))

    def Download(self, request: pb.JobKey, context: grpc.ServicerContext) -> Iterator[pb.BlobChunk]:
        self.auth(context)
        try:
            job = self.store.get(request.id)
            if job.state != "succeeded":
                raise TrainerError("训练尚未成功完成")
            path = artifact_path(self.store.directory(job.spec.id), job)
            if not path.is_file() or digest(path) != job.artifact_sha256:
                raise TrainerError("训练产物校验失败")
            yield pb.BlobChunk(sha256=job.artifact_sha256, size=job.artifact_size)
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    if not context.is_active():
                        return
                    yield pb.BlobChunk(data=chunk)
        except TrainerError as error:
            context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(error))

    def record_output(self, pipe: BinaryIO, directory: Path) -> None:
        try:
            read = pipe.read1 if isinstance(pipe, io.BufferedReader) else pipe.read
            while chunk := read(4096):
                with self.log_lock:
                    path = directory / "training.log"
                    if path.exists() and path.stat().st_size > LOG_LIMIT:
                        with path.open("rb") as stream:
                            stream.seek(-32000, 2)
                            tail = stream.read()
                        path.write_bytes(tail)
                    with path.open("ab") as output:
                        output.write(chunk)
        finally:
            pipe.close()

    def execute(self, job: Job) -> None:
        directory = self.store.directory(job.spec.id)
        if not engine_info().installed:
            raise TrainerError(engine_info().message)
        process = subprocess.Popen(
            worker_command("ivistek_trainer.worker", "--worker", str(directory)),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        assert process.stdout is not None and process.stdin is not None
        reader = threading.Thread(
            target=self.record_output, args=(process.stdout, directory), daemon=True
        )
        reader.start()
        started = time.monotonic()
        timed_out = False
        try:
            while process.poll() is None:
                if self.stop.wait(0.5) or self.store.get(job.spec.id).state == "cancelling":
                    stop_process_tree(process.pid)
                    break
                if isinstance(job.spec, ExportSpec) and time.monotonic() - started > 900:
                    timed_out = True
                    stop_process_tree(process.pid)
                    break
                self.update_progress(job.spec.id)
            process.wait(timeout=10)
        finally:
            if process.poll() is None:
                stop_process_tree(process.pid)
                process.wait(timeout=10)
            process.stdin.close()
            reader.join(5)
        self.update_progress(job.spec.id)
        with self.store.lock:
            job = self.store.get(job.spec.id)
            if job.state == "cancelling":
                job.state = "cancelled"
            elif self.stop.is_set():
                job.state, job.error = "interrupted", "训练服务停止，任务已中断，可重新创建任务。"
            elif timed_out:
                job.state, job.error = "failed", "ONNX 导出超过 15 分钟，任务已停止，请检查日志。"
            elif process.returncode != 0:
                job.state, job.error = (
                    "failed",
                    "任务执行失败，请查看日志；依赖、设备或内存不足等原因会记录在末尾。",
                )
            else:
                artifact = artifact_path(directory, job)
                if not artifact.is_file() or not 0 < artifact.stat().st_size <= MAX_BYTES:
                    raise TrainerError("任务没有生成有效的模型文件")
                job.artifact_sha256, job.artifact_size = digest(artifact), artifact.stat().st_size
                job.state = "succeeded"
            self.store.save(job)

    def update_progress(self, job_id: str) -> None:
        path = self.store.directory(job_id) / "progress.json"
        try:
            progress = Progress.model_validate_json(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, PermissionError):
            # Progress is telemetry: a concurrent atomic replacement must never kill
            # the worker. The next poll reads the latest complete snapshot.
            return
        with self.store.lock:
            job = self.store.get(job_id)
            if job.progress == progress:
                return
            job.epoch, job.metrics = progress.epoch, progress.metrics
            job.progress = progress
            self.store.save(job)

    def run(self) -> None:
        while not self.stop.is_set():
            with self.store.lock:
                job = next(
                    (
                        job.model_copy(deep=True)
                        for job in self.store.jobs.values()
                        if job.state == "queued"
                    ),
                    None,
                )
                if job:
                    job.state = "running"
                    self.store.save(job)
            if not job:
                self.wake.wait(1)
                self.wake.clear()
                continue
            try:
                self.execute(job)
            except Exception as error:
                logging.getLogger(__name__).exception("Training task failed")
                with self.store.lock:
                    current = self.store.get(job.spec.id)
                    current.state = "cancelled" if current.state == "cancelling" else "failed"
                    current.error = str(error)[:1000]
                    self.store.save(current)
