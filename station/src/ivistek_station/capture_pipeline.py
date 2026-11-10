"""Latest raw frame fans out to independent JPEG and video encoders."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import cast

import cv2
import numpy as np
from ivistek_runtime.video import MAX_FRAME_BYTES
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from .capture_transport import CaptureStatus
from .video_encoder import VideoEncoder


class DetectionSample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    session_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    fps: int = Field(ge=1, le=30)
    width: int = Field(ge=320, le=2560)


class Consumers(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    snapshot: bool = False
    video: bool = False
    detection: DetectionSample | None = None


@dataclass(frozen=True)
class RawFrame:
    pixels: NDArray[np.uint8]
    sequence: int
    timestamp: float
    sample_time: float
    interval: float


def resize(pixels: NDArray[np.uint8], width: int) -> NDArray[np.uint8]:
    height, original = pixels.shape[:2]
    scale = min(1, width / original, 2560 / height)
    return (
        pixels
        if scale >= 1
        else cast(
            NDArray[np.uint8],
            cv2.resize(
                pixels,
                (max(2, int(original * scale)), max(2, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            ),
        )
    )


class Pipeline:
    def __init__(
        self,
        fps: int,
        width: int,
        consumers: Consumers,
        output: Callable[[CaptureStatus, bytes], None],
    ) -> None:
        self.fps, self.width, self.consumers, self.output = fps, width, consumers, output
        self.condition = threading.Condition()
        self.latest: RawFrame | None = None
        self.stopped = False
        self.threads = [
            threading.Thread(target=self.jpeg, daemon=True, name="capture-jpeg"),
            threading.Thread(target=self.video, daemon=True, name="capture-video"),
        ]
        for thread in self.threads:
            thread.start()

    def configure(self, consumers: Consumers) -> None:
        with self.condition:
            self.consumers = consumers
            self.condition.notify_all()

    def publish(self, frame: RawFrame) -> None:
        with self.condition:
            self.latest = frame
            self.condition.notify_all()

    def next(self, after: int) -> tuple[RawFrame | None, Consumers]:
        with self.condition:
            self.condition.wait_for(
                lambda: self.stopped or (self.latest is not None and self.latest.sequence > after),
                timeout=0.25,
            )
            return self.latest, self.consumers

    def metadata(self, frame: RawFrame) -> CaptureStatus:
        return {
            "state": "live",
            "error_code": "",
            "width": frame.pixels.shape[1],
            "height": frame.pixels.shape[0],
            "sequence": frame.sequence,
            "updated": frame.timestamp,
        }

    def jpeg(self) -> None:
        after = 0
        due: dict[str, float] = {}
        while not self.stopped:
            frame, consumers = self.next(after)
            if frame is None or frame.sequence <= after:
                continue
            after = frame.sequence
            specs = [("", self.fps, self.width)] if consumers.snapshot else []
            if job := consumers.detection:
                specs.append((job.session_id, job.fps, job.width))
            due = {key: value for key, value in due.items() if key in {spec[0] for spec in specs}}
            for session_id, fps, width in specs:
                if frame.sample_time + frame.interval / 2 < due.get(session_id, 0):
                    continue
                due[session_id] = max(
                    due.get(session_id, frame.sample_time) + 1 / fps, frame.sample_time
                )
                try:
                    pixels = resize(frame.pixels, width)
                    for quality in (75, 55, 35):
                        ok, encoded = cv2.imencode(
                            ".jpg", pixels, [cv2.IMWRITE_JPEG_QUALITY, quality]
                        )
                        if ok and encoded.nbytes <= MAX_FRAME_BYTES:
                            metadata = self.metadata(frame)
                            metadata["session_id"] = session_id
                            self.output(metadata, encoded.tobytes())
                            break
                    else:
                        self.error("frame_too_large")
                except (cv2.error, ValueError):
                    self.error("read_failed")

    def video(self) -> None:
        after, due = 0, 0.0
        retry_at = 0.0
        encoder: VideoEncoder | None = None
        try:
            while not self.stopped:
                frame, consumers = self.next(after)
                if not consumers.video:
                    if encoder:
                        encoder.close()
                        encoder = None
                    due = 0
                    if frame:
                        after = frame.sequence
                    continue
                if frame is None or frame.sequence <= after:
                    continue
                after = frame.sequence
                if time.monotonic() < retry_at:
                    continue
                if frame.sample_time + frame.interval / 2 < due:
                    continue
                due = max(
                    due + 1 / self.fps if due else frame.sample_time + 1 / self.fps,
                    frame.sample_time,
                )
                try:
                    pixels = resize(frame.pixels, self.width)
                    if encoder is None:
                        encoder = VideoEncoder(
                            pixels.shape[1], pixels.shape[0], min(self.fps, 1 / frame.interval)
                        )
                    fragment = encoder.encode(pixels, frame.timestamp)
                    metadata = self.metadata(frame)
                    metadata["kind"] = "video"
                    metadata["epoch"] = fragment.epoch
                    metadata["sequence"] = fragment.sequence
                    metadata["keyframe"] = fragment.keyframe
                    metadata["init"] = fragment.init
                    self.output(metadata, fragment.data)
                except Exception:
                    # Never propagate raw native exceptions containing source addresses.
                    self.error("video_encode_failed")
                    retry_at = time.monotonic() + 1
                    if encoder:
                        encoder.close()
                    encoder = None
        finally:
            if encoder:
                encoder.close()

    def error(self, code: str) -> None:
        self.output(
            {
                "state": "retrying",
                "error_code": code,
                "width": 0,
                "height": 0,
                "sequence": 0,
                "updated": time.monotonic(),
            },
            b"",
        )

    def close(self) -> None:
        with self.condition:
            self.stopped = True
            self.condition.notify_all()
        for thread in self.threads:
            thread.join(3)
