"""Encode the shared raw capture once; the platform relays bytes without a codec."""

import io
from collections.abc import Buffer
from fractions import Fraction
from uuid import uuid4

import av
import numpy as np
from ivistek_runtime.media import MAX_FRAGMENT_BYTES, Fragment
from numpy.typing import NDArray


class FragmentSink(io.RawIOBase):
    def __init__(self) -> None:
        super().__init__()
        self.data = bytearray()

    def writable(self) -> bool:
        return True

    def write(self, value: Buffer) -> int:
        content = bytes(value)
        if len(self.data) + len(content) > MAX_FRAGMENT_BYTES:
            raise ValueError("Video fragment too large")
        self.data.extend(content)
        return len(content)

    def take(self) -> bytes:
        content = bytes(self.data)
        self.data.clear()
        return content


class VideoEncoder:
    def __init__(self, width: int, height: int, fps: float = 25) -> None:
        self.epoch = uuid4().hex
        self.sink = FragmentSink()
        self.container = av.open(
            self.sink,
            mode="w",
            format="mp4",
            options={
                "movflags": "empty_moov+default_base_moof+frag_every_frame",
                "flush_packets": "1",
            },
        )
        self.stream = self.container.add_stream(
            "libx264", rate=Fraction(fps).limit_denominator(10000)
        )
        self.stream.width, self.stream.height = width - width % 2, height - height % 2
        self.stream.pix_fmt = "yuv420p"
        self.stream.time_base = self.stream.codec_context.time_base = Fraction(1, 90000)
        self.stream.codec_context.thread_count = 2
        self.stream.options = {
            "preset": "ultrafast",
            "tune": "zerolatency",
            "profile": "baseline",
            "level": "5.1",
            "crf": "23",
            "maxrate": "6000k",
            "bufsize": "3000k",
            "bf": "0",
            "g": "30",
        }
        self.origin: float | None = None
        self.last_pts = -1
        self.last_key = -90000
        self.previous_key = False
        self.sequence = 0

    def encode(self, pixels: NDArray[np.uint8], timestamp: float) -> Fragment:
        if self.origin is None:
            self.origin = timestamp
        pts = max(self.last_pts + 1, round((timestamp - self.origin) * 90000))
        self.last_pts = pts
        picture = av.VideoFrame.from_ndarray(pixels, format="bgr24").reformat(
            width=self.stream.width, height=self.stream.height, format="yuv420p"
        )
        picture.pts, picture.time_base = pts, Fraction(1, 90000)
        if pts - self.last_key >= 90000:
            picture.pict_type = av.video.frame.PictureType.I
            self.last_key = pts
        packets = self.stream.encode(picture)
        if len(packets) != 1:
            raise ValueError("Unexpected encoder delay")
        packet = packets[0]
        self.container.mux(packet)
        # MP4 writes init on the first mux, then flushes the preceding sample.
        result = Fragment(
            self.epoch, self.sequence, self.previous_key, self.sequence == 0, self.sink.take()
        )
        self.previous_key = packet.is_keyframe
        self.sequence += 1
        return result

    def close(self) -> None:
        try:
            self.container.close()
        except (av.error.FFmpegError, ValueError, OSError):
            # A failed output write can also make the final trailer fail. The
            # stream is already being discarded; still release its Python sink.
            pass
        finally:
            self.sink.close()
