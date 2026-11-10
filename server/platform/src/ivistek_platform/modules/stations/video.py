"""Bounded browser video relay. Encoding belongs exclusively to the station."""

import asyncio
import threading
import time
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING

import anyio
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from ..projects.models import BusinessError

if TYPE_CHECKING:
    from .service import Stations

MIME = 'video/mp4; codecs="avc1.42C033"'


class PreviewResponse(StreamingResponse):
    """Close even if sending headers fails before the body iterator starts."""

    def __init__(self, stream: AsyncGenerator[bytes], first: bytes) -> None:
        self.preview_stream = stream

        async def content() -> AsyncGenerator[bytes]:
            yield first
            async for chunk in stream:
                yield chunk

        super().__init__(
            content(),
            media_type=MIME,
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
                "X-Content-Type-Options": "nosniff",
            },
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.preview_stream.aclose()


class PreviewVideos:
    def __init__(self, stations: "Stations") -> None:
        self.stations = stations
        self.slots = threading.BoundedSemaphore(8)

    async def stream(self, station_id: str, source_id: str) -> AsyncGenerator[bytes]:
        if not self.slots.acquire(blocking=False):
            raise BusinessError(429, "视频预览已达到并发上限，请关闭其他预览")
        epoch, sequence = "", -1
        last_fresh = time.monotonic()
        try:
            while True:
                try:
                    buffer = await asyncio.to_thread(
                        self.stations.video_preview, station_id, source_id
                    )
                except BusinessError:
                    if epoch:
                        return
                    raise
                packets = await asyncio.to_thread(buffer.read, epoch, sequence)
                if not packets:
                    if time.monotonic() - last_fresh > (3 if epoch else 10):
                        return
                    continue
                for packet in packets:
                    if packet.init and epoch:
                        return  # Restart at init + keyframe after encoder restart or a gap.
                    epoch, sequence = packet.epoch, packet.sequence
                    last_fresh = time.monotonic()
                    yield packet.data
        finally:
            self.slots.release()
