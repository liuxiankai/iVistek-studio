"""Latest-frame-only relay. Demand and frames are bounded, ephemeral and revision scoped."""

import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Frame:
    jpeg: bytes
    revision: int
    boot_id: str
    sequence: int
    received: float
    capture_time_ms: float = 0


class Previews:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.demands: dict[tuple[str, str], float] = {}
        self.frames: dict[tuple[str, str], Frame] = {}

    def prune(self) -> None:
        timestamp = time.monotonic()
        for key, expiry in list(self.demands.items()):
            if expiry < timestamp:
                self.demands.pop(key, None)
                self.frames.pop(key, None)

    def request(self, station_id: str, source_id: str, revision: int, boot_id: str) -> Frame | None:
        with self.lock:
            self.prune()
            key = (station_id, source_id)
            if key not in self.demands and len(self.demands) >= 32:
                raise BlockingIOError("同时预览的视频源过多，请关闭其他预览")
            self.demands[key] = time.monotonic() + 5
            frame = self.frames.get(key)
            if (
                frame
                and frame.revision == revision
                and frame.boot_id == boot_id
                and time.monotonic() - frame.received <= 3
            ):
                return frame
            return None

    def wanted(self, station_id: str) -> list[str]:
        with self.lock:
            self.prune()
            return [source for station, source in self.demands if station == station_id]

    def publish(self, station_id: str, source_id: str, frame: Frame) -> bool:
        with self.lock:
            self.prune()
            key = (station_id, source_id)
            if key not in self.demands:
                return False
            previous = self.frames.get(key)
            if (
                previous
                and previous.revision == frame.revision
                and previous.boot_id == frame.boot_id
                and frame.sequence <= previous.sequence
            ):
                return False
            self.frames[key] = frame
            self.changed.notify_all()
            return True

    def wait_next(
        self, station_id: str, source_id: str, previous: Frame, timeout: float = 1
    ) -> Frame | None:
        """Wait for a newer complete frame without polling storage or retaining a queue."""
        key = (station_id, source_id)
        deadline = time.monotonic() + timeout
        with self.changed:
            while key in self.demands:
                self.prune()
                frame = self.frames.get(key)
                if frame and (frame.revision, frame.boot_id, frame.sequence) != (
                    previous.revision,
                    previous.boot_id,
                    previous.sequence,
                ):
                    return frame
                remaining = deadline - time.monotonic()
                if remaining <= 0 or key not in self.demands:
                    return None
                self.changed.wait(remaining)
        return None

    def clear(self, station_id: str) -> None:
        with self.lock:
            for key in list(self.demands):
                if key[0] == station_id:
                    self.demands.pop(key, None)
                    self.frames.pop(key, None)
            self.changed.notify_all()
