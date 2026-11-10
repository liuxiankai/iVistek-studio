"""Authenticated video demand and bounded GOP retention. No decoding/transcoding."""

import threading
import time
from dataclasses import dataclass

from ivistek_runtime.media import Fragment, VideoBuffer

from ..projects.models import BusinessError


@dataclass
class Demand:
    revision: int
    boot_id: str
    expires: float
    buffer: VideoBuffer


def validate_fragment(packet: Fragment) -> None:
    position = 0
    boxes: list[bytes] = []
    data = packet.data
    while position < len(data):
        if position + 8 > len(data):
            raise ValueError("Truncated MP4 box")
        size = int.from_bytes(data[position : position + 4], "big")
        if size < 8 or position + size > len(data):
            raise ValueError("Invalid MP4 box size")
        boxes.append(data[position + 4 : position + 8])
        position += size
    if boxes != ([b"ftyp", b"moov"] if packet.init else [b"moof", b"mdat"]):
        raise ValueError("Unexpected MP4 fragment")


class VideoRelay:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.demands: dict[tuple[str, str], Demand] = {}

    def prune(self) -> None:
        for key, demand in list(self.demands.items()):
            if demand.expires < time.monotonic():
                demand.buffer.clear()
                del self.demands[key]

    def request(self, station_id: str, source_id: str, revision: int, boot_id: str) -> VideoBuffer:
        with self.lock:
            self.prune()
            key = (station_id, source_id)
            demand = self.demands.get(key)
            if demand and (demand.revision, demand.boot_id) != (revision, boot_id):
                demand.buffer.clear()
                del self.demands[key]
                demand = None
            if demand is None:
                if len(self.demands) >= 8:
                    raise BusinessError(429, "同时预览的视频源过多，请关闭其他预览")
                demand = Demand(revision, boot_id, 0, VideoBuffer())
                self.demands[key] = demand
            demand.expires = time.monotonic() + 5
            return demand.buffer

    def publish(
        self, station_id: str, source_id: str, revision: int, boot_id: str, packet: Fragment
    ) -> bool:
        with self.lock:
            self.prune()
            demand = self.demands.get((station_id, source_id))
            if not demand or (demand.revision, demand.boot_id) != (revision, boot_id):
                return False
            if packet.init and demand.buffer.header == packet:
                return True  # RPC rotation resumes the same encoder, not a new stream.
            demand.buffer.publish(packet)
            return True

    def wanted(self, station_id: str) -> list[str]:
        with self.lock:
            self.prune()
            return [source for station, source in self.demands if station == station_id]

    def clear(self, station_id: str) -> None:
        with self.lock:
            for key in list(self.demands):
                if key[0] == station_id:
                    self.demands.pop(key).buffer.clear()
