"""Bounded supervised decoders with latest-frame handoff and retry backoff."""

import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import BinaryIO

from ivistek_contracts.v1 import station_pb2 as pb
from ivistek_runtime.execution import worker_command
from ivistek_runtime.media import Fragment, VideoBuffer

from .capture_pipeline import Consumers
from .capture_transport import CaptureStatus, read_packet


class Capture:
    def __init__(
        self, root: Path, source: pb.VideoSource, ready: threading.Event | None = None
    ) -> None:
        self.root, self.source = root, source
        self.ready = ready
        self.temporary: tempfile.TemporaryDirectory[str] | None = None
        self.process: subprocess.Popen[bytes] | None = None
        self.started = 0.0
        self.retry_at = 0.0
        self.failures = 0
        self.last_sequence = 0
        self.sequence = 0
        self.consumers = Consumers(snapshot=True)
        self.frames: dict[str, tuple[CaptureStatus, bytes]] = {}
        self.video = VideoBuffer()
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.reader: threading.Thread | None = None
        self.pending: tuple[CaptureStatus, bytes] | None = None
        self.current_frame: tuple[int, bytes] | None = None
        self.latest: CaptureStatus = {
            "state": "connecting",
            "error_code": "",
            "width": 0,
            "height": 0,
            "sequence": 0,
            "updated": time.monotonic(),
        }

    def launch(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="capture-", dir=self.root)
        self.process = subprocess.Popen(
            worker_command("ivistek_station.capture_worker", "--capture-worker"),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        assert self.process.stdin is not None
        config = {
            field.name: getattr(self.source, field.name) for field in self.source.DESCRIPTOR.fields
        }
        config["consumers"] = self.consumers.model_dump()
        self.process.stdin.write((json.dumps(config) + "\n").encode())
        self.process.stdin.flush()
        self.started = time.monotonic()
        self.last_sequence = 0
        self.latest = {
            "state": "connecting",
            "error_code": "",
            "width": 0,
            "height": 0,
            "sequence": 0,
            "updated": self.started,
        }
        assert self.process.stdout is not None
        self.reader = threading.Thread(
            target=self.receive, args=(self.process.stdout,), daemon=True, name="capture-reader"
        )
        self.reader.start()

    def receive(self, stream: BinaryIO) -> None:
        try:
            while packet := read_packet(stream):
                with self.lock:
                    # The reader always drains the decoder. A slow RPC consumer retains
                    # only the newest complete status/image pair, never a video backlog.
                    self.pending = packet
                    metadata, payload = packet
                    if metadata.get("kind") == "video":
                        self.video.publish(
                            Fragment(
                                metadata["epoch"],
                                metadata["sequence"],
                                metadata["keyframe"],
                                metadata["init"],
                                payload,
                            )
                        )
                    elif payload:
                        session_id = metadata.get("session_id", "")
                        if (not session_id and self.consumers.snapshot) or (
                            self.consumers.detection
                            and session_id == self.consumers.detection.session_id
                        ):
                            self.frames[session_id] = packet
                    self.changed.notify_all()
                if self.ready:
                    self.ready.set()
        except (OSError, EOFError, ValueError, TypeError):
            with self.lock:
                self.pending = (
                    {
                        "state": "retrying",
                        "error_code": "worker_stopped",
                        "width": 0,
                        "height": 0,
                        "sequence": 0,
                        "updated": time.monotonic(),
                    },
                    b"",
                )
            if self.ready:
                self.ready.set()

    def stop_process(self) -> None:
        if self.process:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait(timeout=5)
            if self.process.stdin:
                self.process.stdin.close()
            if self.reader:
                self.reader.join(5)
                self.reader = None
            if self.process.stdout:
                self.process.stdout.close()
            self.process = None
        with self.lock:
            self.pending = None
            self.frames.clear()
        self.video.clear()
        self.current_frame = None
        if self.temporary:
            self.temporary.cleanup()
            self.temporary = None

    def close(self) -> None:
        self.closed.set()
        self.stop_process()

    def configure(self, consumers: Consumers) -> None:
        if consumers == self.consumers:
            return
        self.consumers = consumers
        with self.lock:
            allowed = {""} if consumers.snapshot else set()
            if consumers.detection:
                allowed.add(consumers.detection.session_id)
            self.frames = {key: value for key, value in self.frames.items() if key in allowed}
        if not consumers.video:
            self.video.clear()
        if self.process and self.process.stdin:
            self.process.stdin.write((consumers.model_dump_json() + "\n").encode())
            self.process.stdin.flush()

    def packet(self, session_id: str) -> tuple[CaptureStatus, bytes] | None:
        with self.lock:
            frame = self.frames.get(session_id)
            if frame and time.monotonic() - frame[0]["updated"] <= 3:
                return frame
        return None

    def read_status(self) -> None:
        with self.lock:
            packet, self.pending = self.pending, None
        if packet:
            self.latest, jpeg = packet
            self.current_frame = (self.latest["sequence"], jpeg) if jpeg else None

    def tick(self) -> None:
        if self.process is None:
            if self.latest["state"] in {"ended", "error"} or time.monotonic() < self.retry_at:
                return
            self.launch()
        assert self.process is not None
        self.read_status()
        timed_out = time.monotonic() - self.latest["updated"] > 12
        if self.process.poll() is not None or timed_out:
            if self.reader and self.process.poll() is not None:
                self.reader.join(1)
                self.read_status()
            if self.latest["state"] not in {"ended", "error"}:
                self.failures += 1
                self.latest["state"] = "retrying"
                self.latest["error_code"] = (
                    "capture_timeout"
                    if timed_out
                    else self.latest["error_code"] or "worker_stopped"
                )
                self.retry_at = time.monotonic() + min(15, 2 ** min(self.failures, 4))
            self.stop_process()

    def status(self) -> pb.SourceStatus:
        return pb.SourceStatus(
            source_id=self.source.id,
            state=self.latest["state"],
            error_code=self.latest["error_code"],
            width=self.latest["width"],
            height=self.latest["height"],
        )

    def frame(self) -> tuple[int, bytes] | None:
        packet = self.packet("")
        if packet is None or not self.temporary or packet[0]["sequence"] <= self.last_sequence:
            return None
        self.last_sequence = packet[0]["sequence"]
        self.sequence += 1
        self.failures = 0
        return self.sequence, packet[1]
