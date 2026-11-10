"""Bounded encoded-video handoff. Gaps require a new keyframe, never a broken GOP."""

import threading
import time
from collections import deque
from dataclasses import dataclass

MAX_FRAGMENT_BYTES = 1024 * 1024
MAX_VIDEO_BYTES = 8 * 1024 * 1024
MAX_VIDEO_FRAGMENTS = 64


@dataclass(frozen=True)
class Fragment:
    epoch: str
    sequence: int
    keyframe: bool
    init: bool
    data: bytes


class VideoBuffer:
    def __init__(self) -> None:
        self.condition = threading.Condition()
        self.header: Fragment | None = None
        self.frames: deque[Fragment] = deque()
        self.size = 0
        self.last_sequence = 0
        self.updated = 0.0

    def clear(self) -> None:
        with self.condition:
            self.header = None
            self.frames.clear()
            self.size = 0
            self.last_sequence = 0
            self.updated = 0
            self.condition.notify_all()

    def publish(self, packet: Fragment) -> bool:
        if not packet.data or len(packet.data) > MAX_FRAGMENT_BYTES:
            raise ValueError("Invalid video fragment size")
        with self.condition:
            if packet.init:
                if packet.sequence != 0:
                    raise ValueError("Video init must start at zero")
                self.header = packet
                self.frames.clear()
                self.size = 0
                self.last_sequence = 0
            else:
                if not self.header or packet.epoch != self.header.epoch:
                    return False
                if packet.sequence <= self.last_sequence:
                    return False
                gap = packet.sequence != self.last_sequence + 1
                self.last_sequence = packet.sequence
                if gap:
                    self.frames.clear()
                    self.size = 0
                if not self.frames and not packet.keyframe:
                    return False
                self.frames.append(packet)
                self.size += len(packet.data)
                # Retain preceding GOPs for clients already reading. Clearing on
                # every keyframe races those readers and causes periodic resets.
                while self.frames and (
                    self.size > MAX_VIDEO_BYTES or len(self.frames) > MAX_VIDEO_FRAGMENTS
                ):
                    self.size -= len(self.frames.popleft().data)
                    while self.frames and not self.frames[0].keyframe:
                        self.size -= len(self.frames.popleft().data)
            self.updated = time.monotonic()
            self.condition.notify_all()
            return True

    def read(self, epoch: str, after: int, timeout: float = 0.25) -> list[Fragment]:
        """Returns init + newest GOP on join/gap; a caller can detect stream reset."""
        with self.condition:
            if not self.frames or (
                self.header and epoch == self.header.epoch and after >= self.frames[-1].sequence
            ):
                self.condition.wait(timeout)
            if not self.header or not self.frames or time.monotonic() - self.updated > 3:
                return []
            if epoch != self.header.epoch or after < self.frames[0].sequence - 1:
                latest = max(index for index, frame in enumerate(self.frames) if frame.keyframe)
                return [self.header, *list(self.frames)[latest:]]
            return [frame for frame in self.frames if frame.sequence > after]
