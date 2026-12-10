"""One cached model in an interruptible process; no native engine in RPC threads."""

import gc
import multiprocessing as mp
import os
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import wait
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import Protocol, cast

from ivistek_contracts.v1 import inference_pb2 as pb


class Pipe(Protocol):
    def send(self, obj: object) -> None: ...
    def recv(self) -> object: ...
    def poll(self, timeout: float = 0) -> bool: ...
    def close(self) -> None: ...


def worker(pipe: Pipe) -> None:
    parent = mp.parent_process()

    def watch_parent() -> None:
        if parent:
            wait([parent.sentinel])
            os._exit(75)

    threading.Thread(target=watch_parent, daemon=True).start()
    model = None
    key = None
    try:
        import torch
        import ultralytics
        from ultralytics import YOLO
        from ultralytics.engine.results import Results

        from .images import decode_image

        # Release GPU memory after a minute without requests.
        while pipe.poll(60):
            path, content, spec_bytes = cast(tuple[str, bytes, bytes], pipe.recv())
            try:
                started = time.monotonic()
                spec = pb.PredictSpec.FromString(spec_bytes)
                device = (
                    ("0" if torch.cuda.is_available() else "cpu")
                    if spec.device == "auto"
                    else spec.device
                )
                if key != (path, device):
                    model = None
                    gc.collect()
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
                    model = YOLO(path, task="detect")
                    if model.task != "detect":
                        raise ValueError("此版本仅支持目标检测模型")
                    key = (path, device)
                decode_started = time.monotonic()
                pixels = decode_image(content)
                decode_ms = (time.monotonic() - decode_started) * 1000
                assert model is not None
                result = cast(
                    list[Results],
                    model.predict(
                        pixels,
                        conf=spec.confidence,
                        imgsz=spec.image_size,
                        # Deployment contract: centered 114-gray square, also for PT.
                        rect=False,
                        device=device,
                        iou=0.7,
                        max_det=1000,
                        half=False,
                        verbose=False,
                        save=False,
                    ),
                )[0]
                output = pb.Prediction(
                    source_image_sha256=spec.image_sha256,
                    width=pixels.shape[1],
                    height=pixels.shape[0],
                    decode_ms=decode_ms,
                    model_ms=result.speed.get("inference", 0.0),
                )
                output.names.extend(str(result.names[i]) for i in range(len(result.names)))
                assert model.predictor is not None
                actual_device = model.predictor.device
                output.runtime.update(
                    {
                        "ultralytics": str(ultralytics.__version__),
                        "torch": str(torch.__version__),
                        "cuda": str(torch.version.cuda or "none"),
                        "device": str(actual_device),
                        "device_name": str(torch.cuda.get_device_name(actual_device))
                        if actual_device.type == "cuda"
                        else "CPU",
                        "precision": "fp16" if model.predictor.model.fp16 else "fp32",
                        "preprocessing": "exif-bgr-square114-v1",
                        "postprocessing": "single-class-aware-iou0.7-max1000-v1",
                    }
                )
                assert result.boxes is not None
                boxes = result.boxes.cpu()
                for coords, confidence, index in zip(
                    boxes.xyxyn.tolist(), boxes.conf.tolist(), boxes.cls.tolist(), strict=True
                ):
                    x1, y1, x2, y2 = [max(0.0, min(1.0, float(v))) for v in coords]
                    if x2 > x1 and y2 > y1:
                        output.detections.add(
                            class_index=int(index),
                            confidence=confidence,
                            x=x1,
                            y=y1,
                            width=x2 - x1,
                            height=y2 - y1,
                        )
                output.limit_reached = len(boxes) >= 1000
                output.elapsed_ms = (time.monotonic() - started) * 1000
                pipe.send((True, output.SerializeToString()))
            except Exception as error:
                pipe.send((False, f"推理执行失败：{str(error)[:800]}"))
    except (EOFError, BrokenPipeError):
        pass
    except Exception as error:
        try:
            pipe.send((False, f"推理引擎加载失败：{str(error)[:800]}"))
        except (OSError, EOFError):
            pass
    finally:
        pipe.close()


class Engine:
    def __init__(self) -> None:
        self.process: BaseProcess | None = None
        self.pipe: Pipe | None = None
        self.lock = threading.Lock()
        self.stopped = threading.Event()

    def reset(self) -> None:
        if self.process:
            if self.process.is_alive():
                self.process.kill()
            self.process.join(5)
            self.process.close()
            self.process = None
        if self.pipe:
            self.pipe.close()
            self.pipe = None

    def close(self) -> None:
        self.stopped.set()
        with self.lock:
            self.reset()

    def predict(
        self, path: Path, content: bytes, spec: pb.PredictSpec, active: Callable[[], bool]
    ) -> pb.Prediction:
        if not self.lock.acquire(blocking=False):
            raise BlockingIOError("推理设备忙，请稍后重试")
        try:
            if self.stopped.is_set() or not active():
                raise InterruptedError("推理已停止")
            if not self.process or not self.process.is_alive():
                self.reset()
                context = mp.get_context("spawn")
                self.pipe, child = context.Pipe()
                self.process = context.Process(target=worker, args=(child,), daemon=True)
                self.process.start()
                child.close()
            assert self.pipe is not None
            assert self.process is not None
            pipe = self.pipe
            errors: list[Exception] = []

            # Bounded cancellation even when native loading stalls before a large pipe write.
            def send() -> None:
                try:
                    pipe.send((str(path), content, spec.SerializeToString()))
                except Exception as error:
                    errors.append(error)

            sender = threading.Thread(target=send, daemon=True)
            sender.start()
            deadline = time.monotonic() + 180
            try:
                while True:
                    if self.stopped.is_set() or not active() or time.monotonic() >= deadline:
                        raise InterruptedError("推理已取消或超过三分钟时限")
                    if errors:
                        raise OSError("推理进程连接已断开") from errors[0]
                    if pipe.poll(0.1):
                        ok, result = cast(tuple[bool, bytes | str], pipe.recv())
                        if not ok:
                            raise ValueError(result)
                        assert isinstance(result, bytes)
                        return pb.Prediction.FromString(result)
                    if not self.process.is_alive():
                        raise OSError("推理进程意外退出")
            except BaseException:
                self.reset()
                raise
            finally:
                sender.join(5)
        finally:
            self.lock.release()
