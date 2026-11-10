"""Bounded trainer RPC. All resource transfers are streamed and checksum verified."""

import hashlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import grpc
from ivistek_contracts.v1 import training_pb2 as pb
from ivistek_contracts.v1.training_pb2_grpc import TrainingStub
from ivistek_runtime.config import Endpoint
from ivistek_runtime.rpc import connect, credentials


class TrainerClient:
    def __init__(self, endpoint: Endpoint) -> None:
        self.endpoint = endpoint
        self.lock = threading.Lock()
        self.channels: set[grpc.Channel] = set()
        self.closed = False

    @contextmanager
    def connection(self) -> Iterator[grpc.Channel]:
        with connect(self.endpoint) as channel:
            with self.lock:
                if self.closed:
                    raise OSError("训练连接已关闭")
                self.channels.add(channel)
            try:
                yield channel
            finally:
                with self.lock:
                    self.channels.discard(channel)

    def close(self) -> None:
        with self.lock:
            self.closed = True
            channels = list(self.channels)
        for channel in channels:
            channel.close()

    def info(self) -> dict[str, object]:
        with self.connection() as channel:
            result = TrainingStub(channel).Info(
                pb.TrainingEmpty(), timeout=5, metadata=credentials(self.endpoint)
            )
            return {
                "installed": result.installed,
                "engine_version": result.engine_version,
                "message": result.message,
            }

    def upload(self, path: Path, sha: str) -> None:
        def chunks() -> Iterator[pb.BlobChunk]:
            yield pb.BlobChunk(sha256=sha, size=path.stat().st_size)
            with path.open("rb") as source:
                while chunk := source.read(1024 * 1024):
                    yield pb.BlobChunk(data=chunk)

        with self.connection() as channel:
            stub = TrainingStub(channel)
            metadata = credentials(self.endpoint)
            if not stub.HasBlob(pb.BlobKey(sha256=sha), timeout=5, metadata=metadata).exists:
                stub.Upload(chunks(), timeout=600, metadata=metadata)

    def submit(self, spec: pb.TrainingSpec) -> pb.TrainingJob:
        with self.connection() as channel:
            return TrainingStub(channel).Submit(
                spec, timeout=10, metadata=credentials(self.endpoint)
            )

    def submit_export(self, spec: pb.OnnxExportSpec) -> pb.TrainingJob:
        with self.connection() as channel:
            return TrainingStub(channel).SubmitExport(
                spec, timeout=10, metadata=credentials(self.endpoint)
            )

    def get(self, job_id: str, *, cancel: bool = False) -> pb.TrainingJob:
        with self.connection() as channel:
            stub = TrainingStub(channel)
            method = stub.Cancel if cancel else stub.Get
            return method(pb.JobKey(id=job_id), timeout=5, metadata=credentials(self.endpoint))

    def download(self, job: pb.TrainingJob, destination: Path) -> None:
        temporary = destination.with_suffix(".part")
        try:
            with self.connection() as channel, temporary.open("wb") as output:
                incoming = iter(
                    TrainingStub(channel).Download(
                        pb.JobKey(id=job.id), timeout=600, metadata=credentials(self.endpoint)
                    )
                )
                head = next(incoming)
                if (
                    head.data
                    or head.sha256 != job.artifact_sha256
                    or head.size != job.artifact_size
                    or not 0 < head.size <= 10 * 1024**3
                ):
                    raise ValueError("模型传输头校验失败")
                checksum, size = hashlib.sha256(), 0
                for chunk in incoming:
                    if chunk.sha256 or chunk.size:
                        raise ValueError("模型分块无效")
                    size += len(chunk.data)
                    if size > head.size:
                        raise ValueError("模型传输超过声明大小")
                    checksum.update(chunk.data)
                    output.write(chunk.data)
                if size != head.size or checksum.hexdigest() != head.sha256:
                    raise ValueError("模型传输内容校验失败")
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
