"""Isolated video decoder. Credentials arrive on stdin and never enter command lines or logs."""

import json
import math
import os
import sys
import threading
import time
from pathlib import Path
from typing import cast
from urllib.parse import quote, urlsplit, urlunsplit

import numpy as np
from numpy.typing import NDArray

from .capture_pipeline import Consumers, Pipeline, RawFrame
from .capture_transport import CaptureStatus, write_packet

output_lock = threading.Lock()


def output(metadata: CaptureStatus, data: bytes = b"") -> None:
    with output_lock:
        write_packet(sys.stdout.buffer, metadata, data)


def watchdog(pipeline: Pipeline) -> None:
    # A blocking CRT pipe read on Windows can stall native library imports.
    descriptor = sys.stdin.fileno()
    os.set_blocking(descriptor, False)
    pending = bytearray()
    while True:
        try:
            data = os.read(descriptor, 4096)
            if not data:
                os._exit(75)
            pending.extend(data)
            if len(pending) > 65536:
                os._exit(75)
            while b"\n" in pending:
                line, _, rest = pending.partition(b"\n")
                pending = bytearray(rest)
                pipeline.configure(Consumers.model_validate_json(line))
        except BlockingIOError:
            pass
        except OSError:
            os._exit(75)
        except ValueError:
            os._exit(75)
        time.sleep(0.05)


def status(
    state: str,
    error: str = "",
    width: int = 0,
    height: int = 0,
    sequence: int = 0,
    jpeg: bytes = b"",
) -> None:
    output(
        {
            "state": state,
            "error_code": error,
            "width": width,
            "height": height,
            "sequence": sequence,
            "updated": time.monotonic(),
        },
        jpeg,
    )


def main() -> int:
    raw = sys.stdin.buffer.readline(65537)
    if len(raw) > 65536 or not raw.endswith(b"\n"):
        return 2
    config = json.loads(raw)
    os.environ["OPENCV_LOG_LEVEL"] = "SILENT"
    os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
    status("connecting")
    try:
        import cv2

        cv2.setNumThreads(2)
    except Exception:
        status("error", "engine_missing")
        return 2
    address = config["address"]
    is_file = config["kind"] in {"file", "image"}
    if is_file:
        if not Path(address).is_file():
            status("error", "file_missing")
            return 2
    elif config["username"] or config["password"]:
        parsed = urlsplit(address)
        auth = f"{quote(config['username'], safe='')}:{quote(config['password'], safe='')}@"
        address = urlunsplit((parsed.scheme, auth + parsed.netloc, parsed.path, parsed.query, ""))
    capture = cv2.VideoCapture()
    pipeline = Pipeline(
        config["preview_fps"],
        config["preview_width"],
        Consumers.model_validate(config.pop("consumers", {"snapshot": True})),
        output,
    )
    threading.Thread(target=watchdog, args=(pipeline,), daemon=True).start()
    try:
        if config["kind"] == "image":
            # Read once, publish through the same bounded preview/detection pipeline.
            # PIL checks dimensions before allocation; imread does not handle all Windows paths.
            from PIL import Image, ImageOps

            path = Path(address)
            if path.stat().st_size > 40 * 1024 * 1024:
                status("error", "invalid_video")
                return 2
            with Image.open(path) as original:
                if original.width * original.height > 40_000_000 or max(original.size) > 16384:
                    status("error", "invalid_video")
                    return 2
                rgb = ImageOps.exif_transpose(original).convert("RGB")
                rgb.thumbnail((3840, 3840))
                still = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
            sequence = 0
            interval = 1 / max(1, min(30, config["preview_fps"]))
            while True:
                sequence += 1
                timestamp = time.monotonic()
                pipeline.publish(
                    RawFrame(
                        cast(NDArray[np.uint8], still),
                        sequence,
                        timestamp,
                        sequence * interval,
                        interval,
                    )
                )
                time.sleep(interval)
        opened = capture.open(
            address,
            cv2.CAP_FFMPEG,
            [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,
                5000,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC,
                5000,
                cv2.CAP_PROP_N_THREADS,
                2,
            ],
        )
        if not opened:
            status("retrying" if not is_file else "error", "open_failed")
            return 75 if not is_file else 2
        width, height = (
            int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        )
        if width * height > 40_000_000 or max(width, height) > 16384:
            status("error", "invalid_video")
            return 2
        fps = capture.get(cv2.CAP_PROP_FPS)
        fps = min(120.0, fps) if math.isfinite(fps) and fps > 0 else 25.0
        source_interval = 1 / fps
        next_frame, sequence, read_count = time.monotonic(), 0, 0
        while True:
            if is_file:
                time.sleep(max(0, next_frame - time.monotonic()))
                next_frame = max(next_frame + source_interval, time.monotonic())
            ok, frame = capture.read()
            if not ok:
                if is_file and read_count > 0:
                    if config["loop"]:
                        if not capture.set(cv2.CAP_PROP_POS_FRAMES, 0):
                            status("error", "read_failed")
                            return 2
                        read_count = 0
                        continue
                    pipeline.close()
                    status("ended", width=width, height=height, sequence=sequence)
                    return 0
                status(
                    "error" if is_file else "retrying",
                    "invalid_video" if is_file else "read_failed",
                )
                return 2 if is_file else 75
            read_count += 1
            height, width = frame.shape[:2]
            if width * height > 40_000_000 or max(width, height) > 16384:
                status("error", "invalid_video")
                return 2
            sequence += 1
            timestamp = time.monotonic()
            pipeline.publish(
                RawFrame(
                    cast(NDArray[np.uint8], frame),
                    sequence,
                    timestamp,
                    sequence * source_interval if is_file else timestamp,
                    source_interval,
                )
            )
    except Exception:
        status("retrying" if not is_file else "error", "read_failed")
        return 75 if not is_file else 2
    finally:
        pipeline.close()
        capture.release()


if __name__ == "__main__":
    raise SystemExit(main())
