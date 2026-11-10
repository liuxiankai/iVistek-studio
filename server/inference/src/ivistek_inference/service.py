"""Authenticated, bounded model and image transport for detection inference."""

import hashlib
import importlib.metadata
import math
import re
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import grpc
from ivistek_contracts.v1 import inference_pb2 as pb
from ivistek_contracts.v1 import inference_pb2_grpc as rpc
from ivistek_runtime.config import Node
from ivistek_runtime.rpc import authenticate

from .engine import Engine


class Inference(rpc.InferenceServicer):
    def __init__(self, node: Node) -> None:
        self.node, self.token = node, node.endpoint.token()
        self.root = node.data_dir / "models"
        self.engine = Engine()
        self.upload_slot = threading.BoundedSemaphore(1)
        self.predict_slot = threading.BoundedSemaphore(1)

    def prepare(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for path in self.root.glob("*.part"):
            path.unlink()

    def auth(self, context: grpc.ServicerContext) -> None:
        authenticate(
            context, self.token, tuple(self.node.allowed_peers) if self.node.endpoint.tls else ()
        )

    def path(self, sha: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("模型指纹无效")
        return self.root / f"{sha}.pt"

    def Info(self, request: pb.InferenceEmpty, context: grpc.ServicerContext) -> pb.InferenceInfo:
        self.auth(context)
        try:
            version = importlib.metadata.version("ultralytics")
            importlib.metadata.version("torch")
            return pb.InferenceInfo(
                installed=True,
                engine_version=version,
                message="推理引擎已安装，运行时检查模型和设备。",
            )
        except importlib.metadata.PackageNotFoundError:
            return pb.InferenceInfo(message="尚未安装推理引擎，请在服务端安装 inference 依赖。")

    def HasModel(self, request: pb.ModelKey, context: grpc.ServicerContext) -> pb.ModelPresence:
        self.auth(context)
        try:
            path = self.path(request.sha256)
            if not path.is_file():
                return pb.ModelPresence(exists=False)
            with path.open("rb") as source:
                return pb.ModelPresence(
                    exists=hashlib.file_digest(source, "sha256").hexdigest() == request.sha256
                )
        except ValueError as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except OSError:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "推理端存储不可用")

    def UploadModel(
        self, request_iterator: Iterator[pb.ModelChunk], context: grpc.ServicerContext
    ) -> pb.ModelKey:
        self.auth(context)
        if not self.upload_slot.acquire(blocking=False):
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "模型正在传输")
        temporary = None
        try:
            head = next(request_iterator, None)
            if head is None or head.data or not 0 < head.size <= 2 * 1024**3:
                raise ValueError("模型传输头或大小无效")
            destination = self.path(head.sha256)
            checksum, size = hashlib.sha256(), 0
            with tempfile.NamedTemporaryFile(dir=self.root, suffix=".part", delete=False) as output:
                temporary = Path(output.name)
                for chunk in request_iterator:
                    if not context.is_active():
                        raise InterruptedError("模型传输已取消")
                    if chunk.sha256 or chunk.size or not 0 < len(chunk.data) <= 1024**2:
                        raise ValueError("模型分块无效")
                    size += len(chunk.data)
                    if size > head.size:
                        raise ValueError("模型超过声明大小")
                    checksum.update(chunk.data)
                    output.write(chunk.data)
            if size != head.size or checksum.hexdigest() != head.sha256:
                raise ValueError("模型内容校验失败")
            temporary.replace(destination)
            return pb.ModelKey(sha256=head.sha256)
        except ValueError as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except InterruptedError as error:
            context.abort(grpc.StatusCode.CANCELLED, str(error))
        except OSError:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "推理端存储不可用")
        finally:
            if temporary:
                temporary.unlink(missing_ok=True)
            self.upload_slot.release()

    def Predict(
        self, request_iterator: Iterator[pb.PredictChunk], context: grpc.ServicerContext
    ) -> pb.Prediction:
        self.auth(context)
        if not self.predict_slot.acquire(blocking=False):
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "推理设备忙")
        try:
            head = next(request_iterator, None)
            if head is None or head.WhichOneof("payload") != "spec":
                raise ValueError("缺少推理参数")
            spec = head.spec
            path = self.path(spec.model_sha256)
            if (
                not re.fullmatch(r"[0-9a-f]{64}", spec.image_sha256)
                or not 0 < spec.image_size_bytes <= 25 * 1024**2
                or not math.isfinite(spec.confidence)
                or not 0.001 <= spec.confidence <= 1
                or not 64 <= spec.image_size <= 1280
                or spec.image_size % 32
                or not re.fullmatch(r"auto|cpu|[0-9]", spec.device)
            ):
                raise ValueError("推理参数超出允许范围")
            if not path.is_file():
                context.abort(grpc.StatusCode.NOT_FOUND, "模型尚未传输")
            content = bytearray()
            for chunk in request_iterator:
                if not context.is_active():
                    raise InterruptedError("推理已取消")
                if chunk.WhichOneof("payload") != "data" or not 0 < len(chunk.data) <= 1024**2:
                    raise ValueError("图片分块无效")
                if len(content) + len(chunk.data) > spec.image_size_bytes:
                    raise ValueError("图片超过声明大小")
                content.extend(chunk.data)
            if (
                len(content) != spec.image_size_bytes
                or hashlib.sha256(content).hexdigest() != spec.image_sha256
            ):
                raise ValueError("图片内容校验失败")
            return self.engine.predict(path, bytes(content), spec, context.is_active)
        except ValueError as error:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except BlockingIOError as error:
            context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, str(error))
        except InterruptedError as error:
            context.abort(grpc.StatusCode.CANCELLED, str(error))
        except OSError:
            context.abort(grpc.StatusCode.INTERNAL, "推理进程或存储不可用，请重试")
        finally:
            self.predict_slot.release()
