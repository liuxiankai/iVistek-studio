"""Cancellable inference RPC; no access to inference-owned storage."""

import threading
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path

import grpc
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_contracts.v1.inference_pb2_grpc import InferenceStub
from ivistek_runtime.config import Endpoint
from ivistek_runtime.rpc import connect, credentials


def wait_call(call: grpc.Future, cancelled: Callable[[], bool]) -> object:
    try:
        while True:
            if cancelled():
                raise InterruptedError("推理调用已停止")
            try:
                return call.result(timeout=0.25)
            except grpc.FutureTimeoutError:
                continue
    finally:
        if not call.done():
            call.cancel()


class InferenceClient:
    def __init__(self, endpoint: Endpoint) -> None:
        self.endpoint = endpoint
        self.lock = threading.Lock()
        self.transport = ExitStack()
        self.channel: grpc.Channel | None = None
        self.closed = False

    @contextmanager
    def connection(self) -> Iterator[grpc.Channel]:
        # Reuse the authenticated transport for consecutive live frames. Closing the
        # client still cancels in-flight calls; gRPC handles connection recovery.
        with self.lock:
            if self.closed:
                raise InterruptedError("推理连接已关闭")
            if self.channel is None:
                self.channel = self.transport.enter_context(connect(self.endpoint))
            channel = self.channel
        yield channel

    def close(self) -> None:
        with self.lock:
            if self.closed:
                return
            self.closed = True
        self.transport.close()

    def info(self) -> dict[str, object]:
        with self.connection() as channel:
            value = InferenceStub(channel).Info(
                pb.InferenceEmpty(), timeout=5, metadata=credentials(self.endpoint)
            )
            return {
                "installed": value.installed,
                "engine_version": value.engine_version,
                "message": value.message,
            }

    def upload(self, path: Path, sha: str, cancelled: Callable[[], bool]) -> None:
        def chunks() -> Iterator[pb.ModelChunk]:
            yield pb.ModelChunk(sha256=sha, size=path.stat().st_size)
            with path.open("rb") as source:
                while chunk := source.read(1024**2):
                    if cancelled():
                        return
                    yield pb.ModelChunk(data=chunk)

        with self.connection() as channel:
            stub, metadata = InferenceStub(channel), credentials(self.endpoint)
            exists = wait_call(
                stub.HasModel.future(pb.ModelKey(sha256=sha), timeout=30, metadata=metadata),
                cancelled,
            )
            assert isinstance(exists, pb.ModelPresence)
            if not exists.exists:
                wait_call(
                    stub.UploadModel.future(chunks(), timeout=600, metadata=metadata), cancelled
                )

    def predict(
        self, path: Path, spec: pb.PredictSpec, cancelled: Callable[[], bool]
    ) -> pb.Prediction:
        def chunks() -> Iterator[pb.PredictChunk]:
            yield pb.PredictChunk(spec=spec)
            with path.open("rb") as source:
                while chunk := source.read(1024**2):
                    if cancelled():
                        return
                    yield pb.PredictChunk(data=chunk)

        with self.connection() as channel:
            result = wait_call(
                InferenceStub(channel).Predict.future(
                    chunks(), timeout=180, metadata=credentials(self.endpoint)
                ),
                cancelled,
            )
            assert isinstance(result, pb.Prediction)
            return result

    def predict_bytes(
        self, content: bytes, spec: pb.PredictSpec, cancelled: Callable[[], bool]
    ) -> pb.Prediction:
        """Live frames stay in memory; transport and deadline remain explicit."""

        def chunks() -> Iterator[pb.PredictChunk]:
            yield pb.PredictChunk(spec=spec)
            for offset in range(0, len(content), 1024**2):
                if cancelled():
                    return
                yield pb.PredictChunk(data=content[offset : offset + 1024**2])

        with self.connection() as channel:
            result = wait_call(
                InferenceStub(channel).Predict.future(
                    chunks(), timeout=30, metadata=credentials(self.endpoint)
                ),
                cancelled,
            )
            assert isinstance(result, pb.Prediction)
            return result
